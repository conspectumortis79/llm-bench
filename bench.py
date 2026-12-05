import argparse
import http.client
import json
import os
import random
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from tasks import DEMO_SOLUTIONS, OUTPUT_RULE, SYSTEM_PROMPT, TASKS

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DATA_DIR = Path(os.environ.get("LLMBENCH_DATA_DIR", str(ROOT)))
RESULTS = DATA_DIR / "results"
SHOTS = Path(os.environ.get("LLMBENCH_SHOTS_DIR", str(WEB / "shots")))
CHECKER = ROOT / "checker.mjs"
STATIC_CHECKER = ROOT / "quality.mjs"
CONFIG = DATA_DIR / "config.json"
MODELS_CACHE = DATA_DIR / "models_cache.json"

CHECK_WEIGHTS = {"no_errors": 40, "has_content": 20, "animating": 40}
MAX_PARALLEL = 4
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

DEMO_PROFILES = [
    {"model": "demo-fast-coder", "latency": 0.35, "jitter": 0.1, "wrong": [0, 0, 1, 0, 0, 0], "price": {"prompt": 0.5, "completion": 1.5}},
    {"model": "demo-slow-thinker", "latency": 0.95, "jitter": 0.2, "wrong": [1, 1, 0, 2, 99, 2], "price": {"prompt": 3.0, "completion": 15.0}},
]

DATA_LOCK = threading.Lock()
JOB_LOCK = threading.Lock()
JOB = None
CANCEL_EVENT = None
CURRENT_PROVIDERS = {}
PROC_LOCK = threading.Lock()
ACTIVE_PROCS = []
SERVER_INFO = None


class CancelledError(Exception):
    pass


def check_cancel():
    if CANCEL_EVENT is not None and CANCEL_EVENT.is_set():
        raise CancelledError()


def kill_process_group(proc):
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slug(text):
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", text).strip("-").lower()[:60]


def load_config():
    stored = {}
    if CONFIG.exists():
        try:
            stored = json.loads(CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            stored = {}
    return {
        "api_key": stored.get("api_key") or os.environ.get("OPENROUTER_API_KEY", ""),
        "base_url": stored.get("base_url") or os.environ.get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL),
        "from_file": bool(stored.get("api_key")),
        "base_url_from_file": bool(stored.get("base_url")),
    }


def save_config(api_key=None, base_url=None):
    stored = {}
    if CONFIG.exists():
        try:
            stored = json.loads(CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            stored = {}
    if api_key is not None:
        stored["api_key"] = api_key
    if base_url is not None:
        stored["base_url"] = base_url
    CONFIG.write_text(json.dumps(stored, indent=2) + "\n", encoding="utf-8")
    CONFIG.chmod(0o600)
    return stored


def mask_key(key):
    if not key:
        return "(nicht gesetzt)"
    return key[:10] + "…" + key[-4:] if len(key) > 18 else "…"


def ssl_context():
    context = ssl.create_default_context()
    if context.cert_store_stats()["x509_ca"] == 0:
        for candidate in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
            if Path(candidate).exists():
                context.load_verify_locations(cafile=candidate)
                break
    return context


def extract_html(content):
    pairs = re.findall(r"```([\w+-]*)[ \t]*\r?\n(.*?)```", content, re.S)
    html_blocks = [body for lang, body in pairs if lang.lower() in ("html", "htm")]
    if html_blocks:
        return max(html_blocks, key=len).strip()
    doc_blocks = [body for _, body in pairs if "<html" in body.lower() or "<!doctype" in body.lower()]
    if doc_blocks:
        return max(doc_blocks, key=len).strip()
    lowered = content.lower()
    if "<html" in lowered:
        start = lowered.find("<!doctype")
        if start < 0:
            start = lowered.find("<html")
        end = lowered.rfind("</html>")
        if end > start:
            return content[start:end + 7].strip()
    css = [body for lang, body in pairs if lang.lower() == "css"]
    js = [body for lang, body in pairs if lang.lower() in ("js", "javascript")]
    if css or js:
        return (
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><style>"
            + "\n".join(css)
            + "</style></head><body><script>"
            + "\n".join(js)
            + "</script></body></html>"
        )
    return None


def estimate_tokens(text):
    return max(1, len(text) // 4)


def model_pricing(model_id):
    if not MODELS_CACHE.exists():
        return None
    try:
        cache = json.loads(MODELS_CACHE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    for entry in cache.get("models", []):
        if entry.get("id") == model_id:
            if "price_completion_per_mtok" not in entry:
                return None
            return {"prompt": entry.get("price_per_mtok", 0), "completion": entry["price_completion_per_mtok"]}
    return None


def cost_from_pricing(model_id, prompt_tokens, completion_tokens):
    pricing = model_pricing(model_id)
    if not pricing:
        return None
    return (prompt_tokens * pricing["prompt"] + completion_tokens * pricing["completion"]) / 1_000_000


class OpenAIProvider:
    def __init__(self, model, base_url, api_key, temperature, timeout):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.temperature = temperature
        self.timeout = timeout
        self.label = urlparse(self.base_url).netloc or self.base_url
        parsed = urlparse(self.base_url)
        self._scheme = parsed.scheme
        self._host = parsed.hostname
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._prefix = parsed.path.rstrip("/")
        self._conn = None
        self.aborted = False
        self._ssl_context = ssl_context() if self._scheme == "https" else None

    def abort(self):
        self.aborted = True
        conn = self._conn
        self._conn = None
        if conn is not None:
            try:
                if conn.sock is not None:
                    conn.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass

    def _connection(self):
        if self._conn is None:
            cls = http.client.HTTPSConnection if self._scheme == "https" else http.client.HTTPConnection
            self._conn = cls(self._host, self._port, timeout=self.timeout, context=self._ssl_context) if self._scheme == "https" else cls(self._host, self._port, timeout=self.timeout)
        return self._conn

    def _request(self, method, path, body=None):
        if self.aborted:
            raise RuntimeError("Abgebrochen")
        headers = {}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        if "openrouter.ai" in self.base_url:
            headers["HTTP-Referer"] = "http://127.0.0.1:8790"
            headers["X-Title"] = "LLM Code-Benchmark"
        if body is not None:
            headers["Content-Type"] = "application/json"
        last_err = None
        for _ in range(2):
            conn = self._connection()
            try:
                conn.request(method, self._prefix + path, body=body, headers=headers)
                response = conn.getresponse()
                raw = response.read()
                status = response.status
                if response.will_close:
                    self._conn = None
                return status, raw
            except (http.client.HTTPException, OSError) as err:
                last_err = err
                try:
                    conn.close()
                except OSError:
                    pass
                self._conn = None
                if self.aborted:
                    raise RuntimeError("Abgebrochen")
        raise RuntimeError(f"API nicht erreichbar: {last_err}")

    def chat(self, messages):
        payload = {"model": self.model, "messages": messages, "temperature": self.temperature}
        status, raw = self._request("POST", "/chat/completions", json.dumps(payload).encode("utf-8"))
        if status >= 400:
            body = raw.decode("utf-8", errors="replace")[:800]
            raise RuntimeError(f"API HTTP {status}: {body}")
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as err:
            raise RuntimeError(f"Unerwartetes API-Antwortformat: {raw[:500]!r}") from err
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as err:
            raise RuntimeError(f"Unerwartetes API-Antwortformat: {json.dumps(data)[:500]}") from err
        if not isinstance(content, str):
            content = str(content)
        usage = data.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        estimated = prompt_tokens is None or completion_tokens is None
        if estimated:
            prompt_tokens = sum(estimate_tokens(m["content"]) for m in messages)
            completion_tokens = estimate_tokens(content)
        cost = usage.get("cost")
        cost_source = "api" if isinstance(cost, (int, float)) else None
        if cost_source is None and "openrouter.ai" in self.base_url and data.get("id"):
            cost, cost_source = self.fetch_generation_cost(data["id"])
        if cost_source is None:
            cost = cost_from_pricing(self.model, prompt_tokens, completion_tokens)
            if cost is not None:
                cost_source = "estimated"
        return {
            "content": content,
            "tokens": {
                "prompt": prompt_tokens,
                "completion": completion_tokens,
                "total": usage.get("total_tokens") or prompt_tokens + completion_tokens,
                "estimated": estimated,
            },
            "cost": {"usd": float(cost) if cost is not None else None, "source": cost_source},
        }

    def fetch_generation_cost(self, generation_id):
        try:
            status, raw = self._request("GET", "/generation?id=" + urllib.parse.quote(str(generation_id)))
            if status >= 400:
                return None, None
            payload = json.loads(raw.decode("utf-8"))
            total = (payload.get("data") or {}).get("total_cost")
            if isinstance(total, (int, float)):
                return float(total), "generation"
        except (RuntimeError, ValueError):
            pass
        return None, None


class DemoProvider:
    def __init__(self, profile):
        self.profile = profile
        self.model = profile["model"]
        self.label = "demo"

    def chat(self, messages):
        first_user = next(m["content"] for m in messages if m["role"] == "user")
        task_index = next(i for i, t in enumerate(TASKS) if t["prompt"] in first_user)
        attempt = sum(1 for m in messages if m["role"] == "assistant")
        time.sleep(max(0.05, self.profile["latency"] + random.uniform(-self.profile["jitter"], self.profile["jitter"])))
        solution = DEMO_SOLUTIONS[TASKS[task_index]["id"]]
        if attempt < self.profile["wrong"][task_index]:
            if (task_index + attempt) % 2 == 0:
                content = solution.replace("<script>", "<script>\nmissingBootstrap();", 1)
            else:
                content = solution.replace("frame(0);", "", 1)
        else:
            content = solution
        wrapped = "```html\n" + content + "\n```"
        prompt_tokens = sum(estimate_tokens(m["content"]) for m in messages)
        completion_tokens = estimate_tokens(wrapped)
        price = self.profile["price"]
        cost = (prompt_tokens * price["prompt"] + completion_tokens * price["completion"]) / 1_000_000
        return {
            "content": wrapped,
            "tokens": {
                "prompt": prompt_tokens,
                "completion": completion_tokens,
                "total": prompt_tokens + completion_tokens,
                "estimated": True,
            },
            "cost": {"usd": cost, "source": "estimated"},
        }


def run_tool_process(command, timeout_s, poll_s, timeout_label):
    started = time.perf_counter()
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as err:
        return None, str(err), time.perf_counter() - started
    with PROC_LOCK:
        ACTIVE_PROCS.append(proc)
    try:
        deadline = started + timeout_s
        while proc.poll() is None:
            if CANCEL_EVENT is not None and CANCEL_EVENT.is_set():
                kill_process_group(proc)
                return None, "Abgebrochen", time.perf_counter() - started
            if time.perf_counter() > deadline:
                kill_process_group(proc)
                return None, f"{timeout_label} nach {timeout_s}s", time.perf_counter() - started
            time.sleep(poll_s)
        stdout, stderr = proc.communicate()
    finally:
        with PROC_LOCK:
            if proc in ACTIVE_PROCS:
                ACTIVE_PROCS.remove(proc)
    report = None
    lines = [line for line in stdout.splitlines() if line.strip()]
    if lines:
        try:
            parsed = json.loads(lines[-1])
            report = parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            report = None
    return report, stderr, time.perf_counter() - started


def run_checker(html_path, shot_prefix, quick):
    command = ["node", str(CHECKER), str(html_path), str(shot_prefix)]
    if quick:
        command.append("--quick")
    report, stderr, duration = run_tool_process(command, 110, 0.2, "Browser-Check Timeout")
    if report is None or not report.get("ok"):
        detail = (report or {}).get("error") or stderr[-400:] or "Checker ohne Ergebnis"
        return dict(empty_checker_report(), errors=[str(detail)], duration_s=duration)
    if not report.get("a11y"):
        report["a11y"] = empty_a11y()
    if not report.get("performance"):
        report["performance"] = empty_performance()
    report["duration_s"] = duration
    return report


def run_static_check(html_path):
    command = ["node", str(STATIC_CHECKER), str(html_path)]
    nice = shutil.which("nice")
    if nice:
        command = [nice, "-n", "10"] + command
    report, stderr, duration = run_tool_process(command, 60, 0.1, "Statik-Check Timeout")
    if report is None:
        return {"ok": False, "error": stderr[-400:] or "Statik-Checker ohne Ergebnis", "duration_s": duration}
    report["duration_s"] = duration
    return report


PY_CHECKS = ROOT / "checks" / "python"
PHP_CHECKS = ROOT / "checks" / "php"


def extract_python(content):
    match = re.search(r"```python\s*\n(.*?)```", content or "", re.S)
    return match.group(1) if match else None


def extract_php(content):
    match = re.search(r"```php\s*\n(.*?)```", content or "", re.S)
    return match.group(1) if match else None


def run_python_check(candidate_path, task, phase):
    debug = bool(task.get("bugs"))
    harness = PY_CHECKS / ("test_py_debug.py" if debug else "test_py_sheet.py")
    command = [sys.executable, str(harness), str(candidate_path)]
    if not debug:
        command.append(str(phase))
    report, stderr, duration = run_tool_process(command, 60, 0.1, "Python-Check Timeout")
    if report is None:
        return {"passed": 0, "total": 0, "failures": [], "errors": [stderr[-400:] or "Python-Checker ohne Ergebnis"], "duration_s": duration}
    report["duration_s"] = duration
    return report


def run_python_static(candidate_path):
    command = [sys.executable, str(PY_CHECKS / "static_py.py"), str(candidate_path)]
    report, stderr, duration = run_tool_process(command, 60, 0.1, "Python-Statik Timeout")
    if report is None:
        return {"ok": False, "error": stderr[-400:] or "Python-Statik ohne Ergebnis", "duration_s": duration}
    report["duration_s"] = duration
    return report


def run_php_check(candidate_path, task, phase):
    debug = bool(task.get("bugs"))
    if task.get("solid"):
        harness = PHP_CHECKS / "test_php_refactor.php"
    else:
        harness = PHP_CHECKS / ("test_php_debug.php" if debug else "test_php_sheet.php")
    command = ["php", str(harness), str(candidate_path)]
    if not debug and not task.get("solid"):
        command.append(str(phase))
    report, stderr, duration = run_tool_process(command, 120, 0.1, "PHP-Check Timeout")
    if report is None:
        return {"passed": 0, "total": 0, "failures": [], "errors": [stderr[-400:] or "PHP-Checker ohne Ergebnis"], "duration_s": duration}
    report["duration_s"] = duration
    return report


def run_php_static(candidate_path):
    command = ["php", str(PHP_CHECKS / "static_php.php"), str(candidate_path)]
    report, stderr, duration = run_tool_process(command, 60, 0.1, "PHP-Statik Timeout")
    if report is None:
        return {"ok": False, "error": stderr[-400:] or "PHP-Statik ohne Ergebnis", "duration_s": duration}
    report["duration_s"] = duration
    return report


def build_python_feedback(report, label, lang="python"):
    problems = [f"Die Hidden-Tests ({label}) sind nicht vollständig bestanden: {report.get('passed', 0)}/{report.get('total', 0)}."]
    failed = report.get("failures") or []
    if failed:
        problems.append("Fehlgeschlagene Tests: " + ", ".join(failed))
    for error in (report.get("errors") or [])[:3]:
        problems.append("Fehler: " + error.strip().splitlines()[-1])
    return (
        "\n".join(problems)
        + f"\n\nAntworte mit dem vollständigen, korrigierten {lang}-Code in einem einzigen ```{lang} Codeblock. "
        "Keine Erklärungen außerhalb des Codeblocks."
    )


def run_code_task(provider, task, max_corrections, run_id, quick, tag="", progress=None):
    lang = task.get("lang") or "python"
    extract = extract_php if lang == "php" else extract_python
    run_check = run_php_check if lang == "php" else run_python_check
    run_static = run_php_static if lang == "php" else run_python_static
    suffix = ".php" if lang == "php" else ".py"
    phases = task.get("phases") or [{"prompt": task["prompt"]}]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": phases[0]["prompt"] + OUTPUT_RULE},
    ]
    attempts = []
    corrections = 0
    last_report = {"passed": 0, "total": 0, "failures": [], "errors": []}
    for phase_index, phase in enumerate(phases):
        if phase_index > 0:
            messages.append({"role": "user", "content": phase["prompt"]})
        for attempt_index in range(max_corrections + 1):
            check_cancel()
            api_started = time.perf_counter()
            response = provider.chat(messages)
            api_seconds = time.perf_counter() - api_started
            check_cancel()
            code = extract(response["content"])
            static_report = None
            if code is None:
                report = {"passed": 0, "total": 1, "failures": ["code_missing"], "errors": [f"Kein {lang}-Code in der Antwort gefunden"], "duration_s": 0}
            else:
                tmp_dir = Path(tempfile.mkdtemp(prefix="llmbench-code-"))
                candidate = tmp_dir / ("candidate" + suffix)
                candidate.write_text(code, encoding="utf-8")
                try:
                    report = run_check(candidate, task, phase_index + 1)
                    static_report = run_static(candidate)
                    if task.get("solid") and static_report.get("ok") and isinstance((static_report.get("scores") or {}).get("solid"), (int, float)):
                        scores = static_report["scores"]
                        scores["static"] = round((scores["static"] + scores["solid"]) / 2)
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
            check_cancel()
            total = report.get("total") or 0
            score = round(100 * report.get("passed", 0) / total) if total else 0
            code_score = static_quality(static_report)
            attempts.append({
                "index": attempt_index,
                "phase": phase_index + 1,
                "kind": "initial" if attempt_index == 0 else "korrektur",
                "tokens": response["tokens"],
                "cost": response.get("cost") or {"usd": None, "source": None},
                "api_s": round(api_seconds, 2),
                "check_s": round(report.get("duration_s", 0), 2),
                "static_s": round((static_report or {}).get("duration_s", 0), 2),
                "checks": {
                    "tests_passed": report.get("passed", 0),
                    "tests_total": total,
                    "no_errors": score == 100,
                    "has_content": code is not None,
                },
                "quality": score,
                "fps": 0,
                "diff_ratio": None,
                "distinct_colors": None,
                "load_ms": None,
                "a11y": empty_a11y(),
                "performance": empty_performance(),
                "static_quality": code_score,
                "static": static_report,
                "errors": (report.get("failures") or []) + (report.get("errors") or []),
                "warnings": [m["message"] for m in (static_report or {}).get("messages", []) if m.get("severity") == "warning"][:12],
                "code": code or "",
            })
            messages.append({"role": "assistant", "content": response["content"]})
            label = f"Phase {phase_index + 1} · " + ("Initial" if attempt_index == 0 else f"Korrektur {attempt_index}")
            print(f"  {tag}{task['title']} · {label}: Tests {report.get('passed', 0)}/{total} · Code {code_score}%", flush=True)
            if progress:
                progress({"phase": "attempt", "task": task["title"], "attempt": label, "quality": score, "code_quality": code_score})
            last_report = report
            if score == 100:
                break
            if attempt_index == max_corrections:
                break
            corrections += 1
            messages.append({"role": "user", "content": build_python_feedback(report, label, lang)})
    total_tokens = {
        "prompt": sum(a["tokens"]["prompt"] for a in attempts),
        "completion": sum(a["tokens"]["completion"] for a in attempts),
        "total": sum(a["tokens"]["total"] for a in attempts),
        "estimated": any(a["tokens"]["estimated"] for a in attempts),
    }
    api_time = sum(a["api_s"] for a in attempts)
    check_time = sum(a["check_s"] for a in attempts)
    static_time = sum(a["static_s"] for a in attempts)
    last_attempt = attempts[-1]
    final_quality = last_attempt["quality"]
    final_static_quality = last_attempt.get("static_quality")
    initial_static_quality = attempts[0].get("static_quality")
    static_gain = None
    if isinstance(final_static_quality, (int, float)) and isinstance(initial_static_quality, (int, float)):
        static_gain = final_static_quality - initial_static_quality
    cost_values = [a["cost"]["usd"] for a in attempts]
    cost_complete = all(v is not None for v in cost_values)
    debug = None
    if task.get("bugs"):
        debug = {"fixed": len(last_report.get("bugs_fixed") or []), "total": last_report.get("bugs_total") or len(task["bugs"])}
    return {
        "id": task["id"],
        "title": task["title"],
        "lang": lang,
        "quality": final_quality,
        "success": final_quality == 100,
        "corrections": corrections,
        "first_try": final_quality == 100 and corrections == 0,
        "tokens": total_tokens,
        "cost": {"usd": sum(cost_values) if cost_complete else None, "estimated": any(a["cost"]["source"] == "estimated" for a in attempts)},
        "duration_s": round(api_time + check_time + static_time, 2),
        "api_time_s": round(api_time, 2),
        "static_time_s": round(static_time, 2),
        "tokens_per_s": round(total_tokens["completion"] / api_time, 1) if api_time > 0 else 0,
        "fps": 0,
        "checks": last_attempt["checks"],
        "tests": {"passed": last_report.get("passed", 0), "total": last_report.get("total") or 0},
        "debug": debug,
        "a11y": empty_a11y(),
        "performance": empty_performance(),
        "static_quality": final_static_quality,
        "initial_static_quality": initial_static_quality,
        "static_gain": static_gain,
        "static": static_summary(last_attempt.get("static")),
        "errors": last_attempt.get("errors", []),
        "warnings": last_attempt.get("warnings", []),
        "attempts": attempts,
        "final_code": last_attempt["code"],
        "shots": {"a": None, "b": None},
    }


def empty_a11y():
    return {"critical": 0, "serious": 0, "moderate": 0, "minor": 0, "violations": []}


def empty_performance():
    return {
        "long_tasks": 0,
        "long_task_ms": 0,
        "frame_ms": {"p50": None, "p95": None, "p99": None},
        "heap_mb": 0,
        "nodes": 0,
        "layouts": 0,
        "style_recalcs": 0,
        "script_ms": 0,
        "task_ms": 0,
    }


def empty_checker_report():
    return {
        "checks": {key: False for key in CHECK_WEIGHTS},
        "fps": 0,
        "errors": [],
        "warnings": [],
        "duration_s": 0,
        "a11y": empty_a11y(),
        "performance": empty_performance(),
    }


def static_quality(report):
    if not report or not report.get("ok"):
        return None
    value = (report.get("scores") or {}).get("static")
    return value if isinstance(value, (int, float)) else None


def static_summary(report):
    if not report:
        return None
    return {
        "ok": bool(report.get("ok")),
        "sloc": report.get("sloc", 0),
        "errors": (report.get("totals") or {}).get("errors", 0),
        "warnings": (report.get("totals") or {}).get("warnings", 0),
        "security_high": (report.get("security") or {}).get("high", 0),
        "security_medium": (report.get("security") or {}).get("medium", 0),
        "density": report.get("density") or {},
        "complexity": report.get("complexity") or {},
        "duplication": report.get("duplication") or {},
        "format": report.get("format") or {},
        "scores": report.get("scores") or {},
        "solid": report.get("solid"),
        "messages": (report.get("messages") or [])[:12],
        "error": report.get("error"),
        "tool_errors": report.get("tool_errors") or [],
    }


def quality_score(checks):
    return sum(weight for key, weight in CHECK_WEIGHTS.items() if checks.get(key))


def build_feedback(code_missing, report):
    problems = []
    if code_missing:
        problems.append("In deiner Antwort war kein vollständiges HTML-Dokument in einem ```html Codeblock enthalten.")
    js_errors = []
    for error in report.get("errors", []):
        if error == "Kein HTML-Code in der Antwort gefunden":
            continue
        if error.startswith(("Abgebrochen", "Browser-Check Timeout", "Statik-Check Timeout", "Checker-Timeout", "Kein Chromium")):
            problems.append("Die automatische Prüfung wurde nicht abgeschlossen: " + error)
        else:
            js_errors.append(error)
    for error in js_errors[:5]:
        problems.append("JavaScript-Fehler: " + error)
    checks = report.get("checks", {})
    if not code_missing and not checks.get("has_content"):
        problems.append("Die Seite rendert keinen sichtbaren Inhalt (Screenshot ist einfarbig/leer).")
    if not code_missing and not checks.get("animating"):
        problems.append("Die Szene ist statisch: zwei Screenshots im Abstand von Sekunden sind praktisch identisch, es ist keine Animation erkennbar.")
    return (
        "Deine Lösung hat die automatische Browser-Prüfung nicht bestanden.\n"
        "Probleme:\n- " + "\n- ".join(problems) + "\n\n"
        "Antworte mit dem vollständigen, korrigierten HTML-Dokument in einem einzigen ```html Codeblock. "
        "Keine Erklärungen außerhalb des Codeblocks."
    )


def run_task(provider, task, max_corrections, run_id, quick, tag="", progress=None):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task["prompt"] + OUTPUT_RULE},
    ]
    attempts = []
    corrections = 0
    shot_dir = SHOTS / run_id
    shot_dir.mkdir(parents=True, exist_ok=True)
    shot_prefix = shot_dir / task["id"]
    for attempt_index in range(max_corrections + 1):
        check_cancel()
        api_started = time.perf_counter()
        response = provider.chat(messages)
        api_seconds = time.perf_counter() - api_started
        check_cancel()
        code = extract_html(response["content"])
        code_missing = code is None
        static_report = None
        if code_missing:
            report = dict(empty_checker_report(), errors=["Kein HTML-Code in der Antwort gefunden"])
        else:
            tmp_dir = Path(tempfile.mkdtemp(prefix="llmbench-"))
            html_path = tmp_dir / "candidate.html"
            html_path.write_text(code, encoding="utf-8")
            try:
                report = run_checker(html_path, shot_prefix, quick)
                static_report = run_static_check(html_path)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        check_cancel()
        score = quality_score(report["checks"])
        code_score = static_quality(static_report)
        attempts.append({
            "index": attempt_index,
            "kind": "initial" if attempt_index == 0 else "korrektur",
            "tokens": response["tokens"],
            "cost": response.get("cost") or {"usd": None, "source": None},
            "api_s": round(api_seconds, 2),
            "check_s": round(report.get("duration_s", 0), 2),
            "static_s": round((static_report or {}).get("duration_s", 0), 2),
            "checks": report["checks"],
            "quality": score,
            "fps": report.get("fps", 0),
            "diff_ratio": report.get("diff_ratio"),
            "distinct_colors": report.get("distinct_colors"),
            "load_ms": report.get("load_ms"),
            "a11y": report.get("a11y", empty_a11y()),
            "performance": report.get("performance", empty_performance()),
            "static_quality": code_score,
            "static": static_report,
            "errors": report.get("errors", []),
            "warnings": report.get("warnings", []),
            "code": code or "",
        })
        messages.append({"role": "assistant", "content": response["content"]})
        label = "Initial" if attempt_index == 0 else f"Korrektur {attempt_index}"
        code_text = f" · Code {code_score}%" if code_score is not None else ""
        print(f"  {tag}{task['title']} · {label}: Qualität {score}%{code_text} · FPS {report.get('fps', 0)} · {response['tokens']['total']} Tokens · {api_seconds:.1f}s API", flush=True)
        if progress:
            progress({"phase": "attempt", "task": task["title"], "attempt": label, "quality": score, "code_quality": code_score})
        if score == 100:
            break
        if attempt_index == max_corrections:
            break
        corrections += 1
        messages.append({"role": "user", "content": build_feedback(code_missing, report)})
    total_tokens = {
        "prompt": sum(a["tokens"]["prompt"] for a in attempts),
        "completion": sum(a["tokens"]["completion"] for a in attempts),
        "total": sum(a["tokens"]["total"] for a in attempts),
        "estimated": any(a["tokens"]["estimated"] for a in attempts),
    }
    api_time = sum(a["api_s"] for a in attempts)
    check_time = sum(a["check_s"] for a in attempts)
    static_time = sum(a["static_s"] for a in attempts)
    last_attempt = attempts[-1]
    final_quality = last_attempt["quality"]
    final_static_quality = last_attempt.get("static_quality")
    initial_static_quality = attempts[0].get("static_quality")
    static_gain = None
    if isinstance(final_static_quality, (int, float)) and isinstance(initial_static_quality, (int, float)):
        static_gain = final_static_quality - initial_static_quality
    success = final_quality == 100
    cost_values = [a["cost"]["usd"] for a in attempts]
    cost_complete = all(v is not None for v in cost_values)
    task_cost = {
        "usd": sum(cost_values) if cost_complete else None,
        "estimated": any(a["cost"]["source"] == "estimated" for a in attempts),
    }
    has_shots = (shot_dir / f"{task['id']}_a.png").exists()
    return {
        "id": task["id"],
        "title": task["title"],
        "quality": final_quality,
        "success": success,
        "corrections": corrections,
        "first_try": success and corrections == 0,
        "tokens": total_tokens,
        "cost": task_cost,
        "duration_s": round(api_time + check_time + static_time, 2),
        "api_time_s": round(api_time, 2),
        "static_time_s": round(static_time, 2),
        "tokens_per_s": round(total_tokens["completion"] / api_time, 1) if api_time > 0 else 0,
        "fps": last_attempt.get("fps", 0),
        "checks": last_attempt["checks"],
        "a11y": last_attempt.get("a11y", empty_a11y()),
        "performance": last_attempt.get("performance", empty_performance()),
        "static_quality": final_static_quality,
        "initial_static_quality": initial_static_quality,
        "static_gain": static_gain,
        "static": static_summary(last_attempt.get("static")),
        "errors": last_attempt.get("errors", []),
        "warnings": last_attempt.get("warnings", []),
        "attempts": attempts,
        "final_code": last_attempt["code"],
        "shots": {
            "a": f"shots/{run_id}/{task['id']}_a.png" if has_shots else None,
            "b": f"shots/{run_id}/{task['id']}_b.png" if has_shots else None,
        },
    }


def execute_run(provider, tasks, max_corrections, quick, demo, temperature=None, tag="", progress=None):
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + slug(provider.model)
    print(f"\nRun {run_id} · Modell {provider.model} · Provider {provider.label}", flush=True)
    task_results = []
    aborted = False
    for index, task in enumerate(tasks):
        if CANCEL_EVENT is not None and CANCEL_EVENT.is_set():
            aborted = True
            task_results.extend({"id": t["id"], "title": t["title"], "error": "Abgebrochen"} for t in tasks[index:])
            break
        if progress:
            progress({"phase": "task_start", "task": task["title"], "completed": index})
        print(f"  {tag}Aufgabe: {task['title']}", flush=True)
        try:
            result = run_code_task(provider, task, max_corrections, run_id, quick, tag, progress) if task.get("lang") in ("python", "php") else run_task(provider, task, max_corrections, run_id, quick, tag, progress)
            task_results.append(result)
            if progress:
                progress({"phase": "task_done", "task": task["title"], "completed": index + 1, "quality": result["quality"], "success": result["success"], "code_quality": result.get("static_quality")})
        except CancelledError:
            aborted = True
            task_results.extend({"id": t["id"], "title": t["title"], "error": "Abgebrochen"} for t in tasks[index:])
            break
        except Exception as err:
            print(f"  {tag}{task['title']} ABBRUCH: {err}", flush=True)
            task_results.append({"id": task["id"], "title": task["title"], "error": str(err)})
            if progress:
                progress({"phase": "task_done", "task": task["title"], "completed": index + 1, "quality": None, "success": False})
            if CANCEL_EVENT is not None and CANCEL_EVENT.is_set():
                aborted = True
                task_results.extend({"id": t["id"], "title": t["title"], "error": "Abgebrochen"} for t in tasks[index + 1:])
                break
    run = {
        "run": {
            "id": run_id,
            "model": provider.model,
            "provider": provider.label,
            "timestamp": now_iso(),
            "max_corrections": max_corrections,
            "demo": demo,
            "temperature": temperature,
            "aborted": aborted,
        },
        "tasks": task_results,
    }
    with DATA_LOCK:
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / f"{run_id}.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
        rebuild_data()
    print_summary(run, tag)
    return run


def print_summary(run, tag=""):
    ok_tasks = [t for t in run["tasks"] if "error" not in t]
    print(f"\n  {tag}Zusammenfassung {run['run']['model']}:", flush=True)
    for task in run["tasks"]:
        if "error" in task:
            print(f"  {tag}{task['title']:<30} FEHLER: {task['error'][:80]}", flush=True)
            continue
        status = "BESTANDEN" if task["success"] else "DURCHGEFALLEN"
        cost_text = f"${task['cost']['usd']:.4f}" if task.get("cost", {}).get("usd") is not None else "–"
        code_text = f" · Code {task['static_quality']:>3}%" if isinstance(task.get("static_quality"), (int, float)) else ""
        print(
            f"  {tag}{task['title']:<30} Qualität {task['quality']:>3}%{code_text} · "
            f"{task['tokens']['total']:>7} Tokens · {cost_text:>9} · {task['duration_s']:>6.1f}s · "
            f"{task['corrections']} Korrekturen · {status}",
            flush=True,
        )
    if ok_tasks:
        avg_quality = sum(t["quality"] for t in ok_tasks) / len(ok_tasks)
        code_tasks = [t for t in ok_tasks if isinstance(t.get("static_quality"), (int, float))]
        avg_code = sum(t["static_quality"] for t in code_tasks) / len(code_tasks) if code_tasks else None
        total_tokens = sum(t["tokens"]["total"] for t in ok_tasks)
        total_time = sum(t["duration_s"] for t in ok_tasks)
        total_corrections = sum(t["corrections"] for t in ok_tasks)
        code_summary = f" · Ø Code {avg_code:.0f}%" if avg_code is not None else ""
        print(
            f"  {tag}Ø Qualität {avg_quality:.0f}%{code_summary} · Σ Tokens {total_tokens} · "
            f"Σ Zeit {total_time:.1f}s · Σ Korrekturen {total_corrections}",
            flush=True,
        )


def rebuild_data():
    WEB.mkdir(exist_ok=True)
    runs = []
    if RESULTS.exists():
        for file in sorted(RESULTS.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as err:
                print(f"Warnung: {file.name} übersprungen ({err})")
                continue
            meta = data.get("run") if isinstance(data, dict) else None
            if not isinstance(meta, dict) or not isinstance(meta.get("timestamp"), str) or not isinstance(data.get("tasks"), list):
                print(f"Warnung: {file.name} übersprungen (ungültiges Run-Format)")
                continue
            runs.append(data)
    runs.sort(key=lambda r: r["run"]["timestamp"])
    payload = {"generated": now_iso(), "runs": runs}
    target = DATA_DIR / "data.js"
    target.write_text(
        "window.BENCH_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    return len(runs)


def select_tasks(spec):
    if spec == "all":
        return TASKS
    wanted = [s.strip() for s in spec.split(",") if s.strip()]
    selected = [t for t in TASKS if t["id"] in wanted]
    missing = set(wanted) - {t["id"] for t in selected}
    if missing:
        raise SystemExit(f"Unbekannte Task-IDs: {', '.join(sorted(missing))}. Verfügbar: {', '.join(t['id'] for t in TASKS)}")
    return selected


def resolve_api(args):
    cfg = load_config()
    api_key = args.api_key if args.api_key is not None else (cfg["api_key"] or os.environ.get("OPENAI_API_KEY", ""))
    if args.base_url:
        base_url = args.base_url
    elif cfg["base_url_from_file"]:
        base_url = cfg["base_url"]
    else:
        base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    return api_key, base_url


def run_providers_parallel(providers, tasks, max_corrections, quick, demo, temperature=None):
    def single(provider):
        tag = f"[{provider.model}] " if len(providers) > 1 else ""
        return execute_run(provider, tasks, max_corrections, quick, demo, temperature, tag)

    if len(providers) == 1:
        return [single(providers[0])]
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        return list(pool.map(single, providers))


def command_run(args):
    models = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else ([args.model] if args.model else [])
    if not models:
        raise SystemExit("Bitte --model oder --models angeben.")
    if len(models) > MAX_PARALLEL:
        raise SystemExit(f"Maximal {MAX_PARALLEL} Modelle gleichzeitig, bekommen: {len(models)}")
    duplicates = sorted({m for m in models if models.count(m) > 1})
    if duplicates:
        raise SystemExit(f"Doppelte Modell-IDs: {', '.join(duplicates)}")
    if args.max_corrections < 0:
        raise SystemExit("--max-corrections muss >= 0 sein.")
    api_key, base_url = resolve_api(args)
    if not api_key and "openrouter.ai" in base_url:
        raise SystemExit("Kein API-Key. Hinterlegen mit: python3 bench.py config --api-key sk-or-…")
    tasks = select_tasks(args.tasks)
    providers = [OpenAIProvider(m, base_url, api_key, args.temperature, args.timeout) for m in models]
    run_providers_parallel(providers, tasks, args.max_corrections, args.quick, False, args.temperature)
    print(f"\nReport: {(WEB / 'index.html').as_uri()}")


def command_demo(args):
    providers = [DemoProvider(p) for p in DEMO_PROFILES]
    run_providers_parallel(providers, TASKS, 3, True, True)
    print(f"\nReport: {(WEB / 'index.html').as_uri()}")


def command_selftest(args):
    failures = 0
    for task in TASKS:
        tmp_dir = Path(tempfile.mkdtemp(prefix="llmbench-selftest-"))
        html_path = tmp_dir / "reference.html"
        html_path.write_text(DEMO_SOLUTIONS[task["id"]], encoding="utf-8")
        shot_prefix = tmp_dir / task["id"]
        try:
            report = run_checker(html_path, shot_prefix, True)
            static_report = run_static_check(html_path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        checks = report["checks"]
        static_ok = bool(static_report.get("ok"))
        passed = all(checks.values()) and static_ok
        if not passed:
            failures += 1
        detail = ", ".join(f"{k}={'ja' if v else 'NEIN'}" for k, v in checks.items())
        code_score = static_quality(static_report)
        code_text = f" · Code {code_score}%" if code_score is not None else " · Code NEIN"
        print(f"  {task['id']:<16} {'PASS' if passed else 'FAIL'} · {detail}{code_text} · FPS {report.get('fps', 0)}")
        for error in report.get("errors", []):
            print(f"    Fehler: {error}")
        for error in static_report.get("tool_errors", []):
            print(f"    Statik: {error}")
        if static_report.get("error"):
            print(f"    Statik: {static_report['error']}")
    if failures:
        raise SystemExit(f"{failures} Selftests fehlgeschlagen")
    print("Alle Selftests bestanden.")


def command_report(args):
    count = rebuild_data()
    print(f"{count} Runs im Report. Öffne: {(WEB / 'index.html').as_uri()}")


def command_config(args):
    if args.api_key is not None or args.base_url is not None:
        save_config(args.api_key, args.base_url)
    cfg = load_config()
    print(f"Base-URL: {cfg['base_url']}")
    print(f"API-Key:  {mask_key(cfg['api_key'])} ({'config.json' if cfg['from_file'] else 'Umgebung'})")


def fetch_models(refresh=False):
    if MODELS_CACHE.exists() and not refresh:
        try:
            cache = json.loads(MODELS_CACHE.read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(cache["fetched"])
            if (datetime.now(timezone.utc) - fetched).total_seconds() < 86400:
                return cache["models"]
        except (json.JSONDecodeError, KeyError, ValueError):
            pass
    cfg = load_config()
    if not cfg["api_key"]:
        raise RuntimeError("Kein API-Key konfiguriert. Bitte: python3 bench.py config --api-key sk-or-…")
    request = urllib.request.Request(
        cfg["base_url"].rstrip("/") + "/models",
        headers={"Authorization": "Bearer " + cfg["api_key"]},
    )
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Modell-Liste HTTP {err.code}: {body}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"Modell-Liste nicht erreichbar: {err.reason}") from err
    models = []
    for entry in data.get("data", []):
        pricing = entry.get("pricing") or {}
        try:
            price = float(pricing.get("prompt", 0)) * 1_000_000
        except (TypeError, ValueError):
            price = 0
        try:
            price_completion = float(pricing.get("completion", 0)) * 1_000_000
        except (TypeError, ValueError):
            price_completion = 0
        models.append({
            "id": entry.get("id"),
            "name": entry.get("name") or entry.get("id"),
            "context": entry.get("context_length") or 0,
            "price_per_mtok": round(price, 2),
            "price_completion_per_mtok": round(price_completion, 2),
        })
    models.sort(key=lambda m: m["id"])
    MODELS_CACHE.write_text(json.dumps({"fetched": now_iso(), "models": models}, ensure_ascii=False), encoding="utf-8")
    return models


def fetch_credits():
    cfg = load_config()
    if "openrouter.ai" not in cfg["base_url"]:
        return {"supported": False}
    if not cfg["api_key"]:
        return {"supported": True, "balance": None, "error": "Kein API-Key konfiguriert. Bitte: python3 bench.py config --api-key sk-or-…"}
    request = urllib.request.Request(
        cfg["base_url"].rstrip("/") + "/credits",
        headers={"Authorization": "Bearer " + cfg["api_key"]},
    )
    try:
        with urllib.request.urlopen(request, timeout=15, context=ssl_context()) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")[:400]
        return {"supported": True, "balance": None, "error": f"Guthaben-Abfrage HTTP {err.code}: {body}"}
    except (OSError, ValueError) as err:
        return {"supported": True, "balance": None, "error": f"Guthaben-Abfrage nicht möglich: {err}"}
    info = data.get("data") or {}
    total_credits = info.get("total_credits")
    total_usage = info.get("total_usage")
    if not isinstance(total_credits, (int, float)) or not isinstance(total_usage, (int, float)):
        return {"supported": True, "balance": None, "error": "Unerwartetes Guthaben-Antwortformat"}
    return {
        "supported": True,
        "balance": round(total_credits - total_usage, 6),
        "total_credits": total_credits,
        "total_usage": total_usage,
    }


def command_models(args):
    try:
        models = fetch_models(args.refresh)
    except RuntimeError as err:
        raise SystemExit(str(err))
    print(f"{len(models)} Modelle verfügbar (Cache: models_cache.json). Beispiele:")
    for model in models[:15]:
        print(f"  {model['id']:<45} {model['name']}")
    print("Auswahl im Report: python3 bench.py serve")


def start_job(models, demo, quick, max_corrections, temperature, task_ids=None):
    global JOB, CANCEL_EVENT
    tasks = select_tasks(",".join(task_ids)) if task_ids else TASKS
    if demo:
        tasks = [t for t in tasks if t.get("lang") not in ("python", "php")]
        if not tasks:
            raise RuntimeError("Keine Demo-Aufgaben in der Auswahl.")
    with JOB_LOCK:
        if JOB and not JOB["done"]:
            raise RuntimeError("Es läuft bereits ein Test-Job.")
        CANCEL_EVENT = threading.Event()
        CURRENT_PROVIDERS.clear()
        JOB = {
            "id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"),
            "started": now_iso(),
            "demo": demo,
            "done": False,
            "cancel_requested": False,
            "models": {
                m: {"status": "pending", "completed": 0, "total": len(tasks), "current": None, "run_id": None, "error": None}
                for m in models
            },
        }
    cfg = load_config()

    def progress_for(model):
        def cb(info):
            with JOB_LOCK:
                state = JOB["models"][model]
                if info["phase"] == "task_start":
                    state["current"] = {"task": info["task"], "attempt": "läuft", "quality": None, "code_quality": None}
                elif info["phase"] == "attempt":
                    state["current"] = {"task": info["task"], "attempt": info["attempt"], "quality": info["quality"], "code_quality": info.get("code_quality")}
                elif info["phase"] == "task_done":
                    state["completed"] = info["completed"]
                    state["current"] = None
        return cb

    def single(model):
        with JOB_LOCK:
            JOB["models"][model]["status"] = "running"
        try:
            if demo:
                profile = next(p for p in DEMO_PROFILES if p["model"] == model)
                provider = DemoProvider(profile)
            else:
                provider = OpenAIProvider(model, cfg["base_url"], cfg["api_key"], temperature, 300)
            CURRENT_PROVIDERS[model] = provider
            tag = f"[{model}] " if len(models) > 1 else ""
            run = execute_run(provider, tasks, max_corrections, quick, demo, temperature, tag, progress_for(model))
            with JOB_LOCK:
                JOB["models"][model]["status"] = "cancelled" if run["run"].get("aborted") else "done"
                JOB["models"][model]["run_id"] = run["run"]["id"]
        except Exception as err:
            with JOB_LOCK:
                cancelled = CANCEL_EVENT is not None and CANCEL_EVENT.is_set()
                JOB["models"][model]["status"] = "cancelled" if cancelled else "error"
                JOB["models"][model]["error"] = None if cancelled else str(err)

    def worker():
        with ThreadPoolExecutor(max_workers=len(models)) as pool:
            list(pool.map(single, models))
        with JOB_LOCK:
            JOB["done"] = True

    threading.Thread(target=worker, daemon=True).start()
    return JOB["id"]


def cancel_job():
    with JOB_LOCK:
        if not JOB or JOB["done"]:
            raise RuntimeError("Kein laufender Test-Job.")
        JOB["cancel_requested"] = True
    if CANCEL_EVENT is not None:
        CANCEL_EVENT.set()
    for provider in list(CURRENT_PROVIDERS.values()):
        abort = getattr(provider, "abort", None)
        if abort:
            abort()
    with PROC_LOCK:
        procs = list(ACTIVE_PROCS)
    for proc in procs:
        kill_process_group(proc)


def reset_all():
    global JOB
    with JOB_LOCK:
        if JOB and not JOB["done"]:
            raise RuntimeError("Es läuft noch ein Test. Bitte zuerst abbrechen.")
    with DATA_LOCK:
        removed = 0
        if RESULTS.exists():
            for file in RESULTS.iterdir():
                if file.suffix == ".json":
                    file.unlink()
                    removed += 1
        if SHOTS.exists():
            for child in SHOTS.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink()
        rebuild_data()
    with JOB_LOCK:
        JOB = None
        CURRENT_PROVIDERS.clear()
    return removed


class ServeHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/data.js":
            target = DATA_DIR / "data.js"
            body = target.read_bytes() if target.exists() else b"window.BENCH_DATA = {\"generated\": null, \"runs\": []};\n"
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/config":
            cfg = load_config()
            self.send_json(200, {"has_key": bool(cfg["api_key"]), "base_url": cfg["base_url"], "masked": mask_key(cfg["api_key"])})
        elif path == "/api/models":
            refresh = "refresh=1" in (urlparse(self.path).query or "")
            try:
                self.send_json(200, {"models": fetch_models(refresh)})
            except RuntimeError as err:
                self.send_json(200, {"models": [], "error": str(err)})
        elif path == "/api/credits":
            self.send_json(200, fetch_credits())
        elif path == "/api/jobs":
            with JOB_LOCK:
                self.send_json(200, JOB or {})
        elif path == "/api/server":
            self.send_json(200, SERVER_INFO or {})
        else:
            super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/reset":
            try:
                removed = reset_all()
            except RuntimeError as err:
                self.send_json(409, {"error": str(err)})
                return
            self.send_json(200, {"ok": True, "removed_runs": removed})
            return
        if path == "/api/cancel":
            try:
                cancel_job()
            except RuntimeError as err:
                self.send_json(409, {"error": str(err)})
                return
            self.send_json(200, {"ok": True})
            return
        if path == "/api/config":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "Ungültiges JSON"})
                return
            if not isinstance(body, dict):
                self.send_json(400, {"error": "JSON-Objekt erwartet"})
                return
            api_key = body.get("api_key")
            base_url = body.get("base_url")
            if api_key is not None and not isinstance(api_key, str):
                self.send_json(400, {"error": "api_key muss ein String sein"})
                return
            if base_url is not None and not isinstance(base_url, str):
                self.send_json(400, {"error": "base_url muss ein String sein"})
                return
            save_config(api_key, base_url)
            cfg = load_config()
            self.send_json(200, {"has_key": bool(cfg["api_key"]), "base_url": cfg["base_url"], "masked": mask_key(cfg["api_key"])})
            return
        if path != "/api/run":
            self.send_json(404, {"error": "Unbekannter Endpunkt"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "Ungültiges JSON"})
            return
        if not isinstance(body, dict):
            self.send_json(400, {"error": "JSON-Objekt erwartet"})
            return
        models = body.get("models") or []
        demo = bool(body.get("demo"))
        if not isinstance(models, list) or not models or not all(isinstance(m, str) for m in models):
            self.send_json(400, {"error": "models muss eine Liste von Modell-IDs sein"})
            return
        if len(models) > MAX_PARALLEL:
            self.send_json(400, {"error": f"Maximal {MAX_PARALLEL} Modelle gleichzeitig"})
            return
        duplicates = sorted({m for m in models if models.count(m) > 1})
        if duplicates:
            self.send_json(400, {"error": f"Doppelte Modell-IDs: {', '.join(duplicates)}"})
            return
        tasks_spec = body.get("tasks")
        if tasks_spec is not None and (not isinstance(tasks_spec, list) or not all(isinstance(t, str) for t in tasks_spec)):
            self.send_json(400, {"error": "tasks muss eine Liste von Task-IDs sein"})
            return
        if demo:
            unknown = [m for m in models if m not in [p["model"] for p in DEMO_PROFILES]]
            if unknown:
                self.send_json(400, {"error": f"Unbekannte Demo-Modelle: {', '.join(unknown)}"})
                return
        else:
            cfg = load_config()
            if not cfg["api_key"]:
                self.send_json(400, {"error": "Kein API-Key konfiguriert. Bitte: python3 bench.py config --api-key sk-or-…"})
                return
        try:
            max_corrections = int(body.get("max_corrections", 3))
            temperature = float(body.get("temperature", 0.2))
        except (TypeError, ValueError):
            self.send_json(400, {"error": "max_corrections und temperature müssen Zahlen sein"})
            return
        if max_corrections < 0:
            self.send_json(400, {"error": "max_corrections muss >= 0 sein"})
            return
        try:
            job_id = start_job(models, demo, bool(body.get("quick")), max_corrections, temperature, body.get("tasks"))
        except RuntimeError as err:
            self.send_json(409, {"error": str(err)})
            return
        except SystemExit as err:
            self.send_json(400, {"error": str(err)})
            return
        self.send_json(200, {"job_id": job_id})


def local_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        sock.close()


def command_serve(args):
    global SERVER_INFO
    rebuild_data()
    try:
        server = ThreadingHTTPServer((args.host, args.port), ServeHandler)
    except OSError as err:
        raise SystemExit(f"Port {args.port} kann nicht gebunden werden ({err}). Anderen Port wählen: python3 bench.py serve --port 8791")
    ip = local_ip()
    SERVER_INFO = {
        "bind": args.host,
        "port": args.port,
        "ip": ip,
        "hostname": socket.gethostname(),
        "started": now_iso(),
    }
    print("Server gestartet:", flush=True)
    print(f"  Bind:            {args.host}:{args.port}", flush=True)
    print(f"  IP (Container/Netz): http://{ip}:{args.port}", flush=True)
    print(f"  Lokal (Host-Mapping): http://127.0.0.1:{args.port}", flush=True)
    print(f"  Hostname:        {socket.gethostname()}", flush=True)
    print("Beenden mit Ctrl+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer beendet.")


def main():
    parser = argparse.ArgumentParser(description="LLM-Code-Benchmark für Animations-Prompts")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Echtes LLM über OpenAI-kompatible API testen (bis zu 4 parallel)")
    run_parser.add_argument("--model", default=None)
    run_parser.add_argument("--models", default=None, help="Kommagetrennte Liste, max. 4, laufen parallel")
    run_parser.add_argument("--base-url", default=None)
    run_parser.add_argument("--api-key", default=None)
    run_parser.add_argument("--temperature", type=float, default=0.2)
    run_parser.add_argument("--max-corrections", type=int, default=3)
    run_parser.add_argument("--tasks", default="all")
    run_parser.add_argument("--quick", action="store_true")
    run_parser.add_argument("--timeout", type=int, default=300)
    run_parser.set_defaults(func=command_run)

    demo_parser = sub.add_parser("demo", help="Demo-Runs ohne API-Key (simulierte Modelle, echte Browser-Checks)")
    demo_parser.set_defaults(func=command_demo)

    selftest_parser = sub.add_parser("selftest", help="Browser-Checker gegen Referenz-Animationen verifizieren")
    selftest_parser.set_defaults(func=command_selftest)

    report_parser = sub.add_parser("report", help="data.js aus results/ neu erzeugen")
    report_parser.set_defaults(func=command_report)

    config_parser = sub.add_parser("config", help="OpenRouter-Konfiguration anzeigen oder setzen")
    config_parser.add_argument("--api-key", default=None)
    config_parser.add_argument("--base-url", default=None)
    config_parser.set_defaults(func=command_config)

    models_parser = sub.add_parser("models", help="Verfügbare OpenRouter-Modelle laden und cachen")
    models_parser.add_argument("--refresh", action="store_true")
    models_parser.set_defaults(func=command_models)

    serve_parser = sub.add_parser("serve", help="Report im Browser mit Test-Steuerung (Dropdown, Parallel-Tests)")
    serve_parser.add_argument("--port", type=int, default=8790)
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.set_defaults(func=command_serve)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
