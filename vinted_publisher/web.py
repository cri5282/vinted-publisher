"""Local web UI for `vinted republish`: runs the CLI as a subprocess and streams its output (SSE)."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HTML = (Path(__file__).parent / "web.html").read_bytes()
# ponytail: single global run, one browser profile can't be driven twice anyway
run = {"proc": None, "lines": [], "id": 0}
lock = threading.Lock()


def _pump(proc):
    for line in proc.stdout:
        run["lines"].append(line.rstrip("\n"))
    proc.wait()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self._send(200, HTML, "text/html; charset=utf-8")
        if self.path.startswith("/events"):
            return self._events()
        self._send(404)

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        rid, sent = run["id"], 0
        try:
            while True:
                lines = run["lines"]
                while sent < len(lines):
                    self.wfile.write(f"data: {json.dumps(lines[sent])}\n\n".encode())
                    sent += 1
                proc = run["proc"]
                if proc is None or (proc.poll() is not None and sent >= len(run["lines"])) or rid != run["id"]:
                    code = proc.returncode if proc else None
                    self.wfile.write(f"event: end\ndata: {json.dumps(code)}\n\n".encode())
                    return
                self.wfile.flush()
                time.sleep(0.3)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        with lock:
            busy = run["proc"] is not None and run["proc"].poll() is None
            if self.path == "/stop":
                if busy:
                    run["proc"].terminate()
                return self._send(200, b"{}")
            if self.path != "/run":
                return self._send(404)
            if busy:
                return self._send(409, b'{"error":"Una ripubblicazione \xc3\xa8 gi\xc3\xa0 in corso."}')
            # Headless scraping of the wardrobe returns 0 items: always headed
            cmd = [sys.executable, "-m", "vinted_publisher.cli", "republish", "--headed"]
            if body.get("dry_run"):
                cmd.append("--dry-run")
            if str(body.get("limit") or "").isdigit():
                cmd += ["--limit", str(body["limit"])]
            ids = ",".join(i for i in str(body.get("only") or "").replace(" ", ",").split(",") if i.isdigit())
            if ids:
                cmd += ["--only", ids]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env={**os.environ, "PYTHONUNBUFFERED": "1"})
            run.update(proc=proc, lines=[], id=run["id"] + 1)
            threading.Thread(target=_pump, args=(proc,), daemon=True).start()
        self._send(200, b"{}")


def serve(port: int = 8765):
    print(f"Apri http://127.0.0.1:{port}  (Ctrl+C per chiudere)")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
