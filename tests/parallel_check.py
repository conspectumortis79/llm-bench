import json
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="llmbench-partest-")
os.environ["LLMBENCH_DATA_DIR"] = TMP
os.environ["LLMBENCH_SHOTS_DIR"] = TMP + "/shots"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench import OpenAIProvider, run_providers_parallel
from tasks import DEMO_SOLUTIONS, TASKS

LATENCY = 0.25
CALLS_PER_MODEL = 5
MODELS = 4
LOG = []
LOG_LOCK = threading.Lock()


class MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        start = time.perf_counter()
        time.sleep(LATENCY)
        prompt = next(m["content"] for m in body["messages"] if m["role"] == "user")
        task = next(t for t in TASKS if t["prompt"] in prompt)
        content = "```html\n" + DEMO_SOLUTIONS[task["id"]] + "\n```"
        payload = json.dumps({
            "id": "gen-mock",
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300, "cost": 0.00042},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        with LOG_LOCK:
            LOG.append({"start": start, "end": time.perf_counter(), "conn": self.client_address[1], "model": body.get("model")})


def max_concurrency(entries):
    events = sorted([(e["start"], 1) for e in entries] + [(e["end"], -1) for e in entries])
    current = best = 0
    for _, delta in events:
        current += delta
        best = max(best, current)
    return best


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    providers = [OpenAIProvider(f"mock-modell-{i}", base, "testkey", 0.2, 30) for i in range(MODELS)]
    client_latencies = []
    lat_lock = threading.Lock()

    def worker(provider):
        for _ in range(CALLS_PER_MODEL):
            started = time.perf_counter()
            response = provider.chat([{"role": "user", "content": TASKS[0]["prompt"]}])
            with lat_lock:
                client_latencies.append((time.perf_counter() - started, response["cost"]))

    print(f"Phase A: {MODELS} Modelle × {CALLS_PER_MODEL} Anfragen, Server-Latenz {LATENCY}s")
    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=MODELS) as pool:
        list(pool.map(worker, providers))
    wall = time.perf_counter() - wall_start
    with LOG_LOCK:
        entries = list(LOG)
    concurrency = max_concurrency(entries)
    connections = len({e["conn"] for e in entries})
    worst = max(lat for lat, _ in client_latencies)
    costs_ok = all(cost["source"] == "api" and abs(cost["usd"] - 0.00042) < 1e-9 for _, cost in client_latencies)
    sequential_estimate = MODELS * CALLS_PER_MODEL * LATENCY
    print(f"  gleichzeitige Anfragen (max): {concurrency} (erwartet {MODELS})")
    print(f"  TCP-Verbindungen: {connections} für {len(entries)} Anfragen (Keep-Alive: erwartet {MODELS})")
    print(f"  Wandzeit: {wall:.2f}s (sequentiell wäre ~{sequential_estimate:.1f}s)")
    print(f"  langsamste Client-Anfrage: {worst:.3f}s (Server-Latenz {LATENCY}s)")
    print(f"  Kosten aus usage.cost übernommen: {costs_ok}")
    checks_a = [
        ("4 Anfragen gleichzeitig in flight", concurrency == MODELS),
        ("eine unabhängige Verbindung je Modell", connections == MODELS),
        ("Wandzeit nahe Einzellaufzeit", wall < CALLS_PER_MODEL * LATENCY * 1.8),
        ("keine Latenz-Inflation durch Parallelität", worst < LATENCY * 2.5),
        ("Kosten-Pfad usage.cost", costs_ok),
    ]

    print("Phase B: komplette Pipeline (4 Modelle parallel, je 1 Aufgabe, Browser- und Statik-Checks)")
    with LOG_LOCK:
        LOG.clear()
    runs = run_providers_parallel(providers, [TASKS[0]], 0, True, False)
    with LOG_LOCK:
        entries_b = list(LOG)
    qualities = [r["tasks"][0]["quality"] for r in runs]
    connections_b = len({e["conn"] for e in entries_b})
    checks_b = [
        ("4 unabhängige Runs", len({r["run"]["id"] for r in runs}) == MODELS),
        ("alle Browser-Checks bestanden", all(q == 100 for q in qualities)),
        ("eine Verbindung je Modell", connections_b == MODELS),
    ]
    server.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    failed = 0
    for label, ok in checks_a + checks_b:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        if not ok:
            failed += 1
    if failed:
        raise SystemExit(f"{failed} Prüfungen fehlgeschlagen")
    print("Parallelitäts-Prüfung bestanden: 4 unabhängige, gleichzeitige OpenRouter-Anfragen ohne gegenseitige Behinderung.")


if __name__ == "__main__":
    main()
