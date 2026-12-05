import argparse
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))


def compose_cmd():
    for cand in (["docker-compose"], ["docker", "compose"]):
        try:
            subprocess.run(cand + ["version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            return cand
        except (OSError, subprocess.CalledProcessError):
            continue
    return None


def wait_ready(url, timeout_s, stop_event):
    deadline = time.time() + timeout_s
    while time.time() < deadline and not stop_event.is_set():
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def open_browser(url):
    if webbrowser.open(url):
        print(f"Browser geöffnet: {url}", flush=True)
    else:
        print(f"Kein Standardbrowser gefunden. Bitte manuell öffnen: {url}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="LLM-Bench per Docker Compose starten und Frontend im Standardbrowser öffnen")
    parser.add_argument("--detached", action="store_true", help="im Hintergrund starten (up -d), danach Browser öffnen und beenden")
    parser.add_argument("--no-open", action="store_true", help="Browser nicht automatisch öffnen")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--timeout", type=int, default=600, help="Sekunden bis zum Server-Ready (inkl. Image-Build)")
    args = parser.parse_args()

    cmd = compose_cmd()
    if cmd is None:
        raise SystemExit("Docker Compose nicht gefunden (docker-compose oder docker compose).")
    url = f"http://127.0.0.1:{args.port}/"
    stop = threading.Event()

    def watcher():
        print(f"Warte auf Server unter {url} …", flush=True)
        if wait_ready(url, args.timeout, stop):
            if not args.no_open:
                open_browser(url)
        elif not stop.is_set():
            print(f"Server nach {args.timeout}s nicht bereit. Logs prüfen: {' '.join(cmd)} logs", flush=True)

    thread = threading.Thread(target=watcher, daemon=True)
    thread.start()

    if args.detached:
        rc = subprocess.run(cmd + ["up", "-d"], cwd=ROOT).returncode
        if rc:
            stop.set()
            sys.exit(rc)
        thread.join(args.timeout + 10)
        sys.exit(0)

    proc = subprocess.Popen(cmd + ["up"], cwd=ROOT)

    def shutdown(signum, frame):
        stop.set()
        proc.terminate()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, shutdown)
        except (ValueError, OSError):
            pass
    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        stop.set()
        proc.terminate()
        rc = proc.wait()
    stop.set()
    thread.join(5)
    sys.exit(rc)


if __name__ == "__main__":
    main()
