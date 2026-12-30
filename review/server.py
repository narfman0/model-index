"""Private review page: shows duplicate groups and stores keep/remove marks. Moves nothing."""
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUT, REPO = "/out", "/repo"
LOCK = threading.Lock()


def read(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


class H(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json", cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            with open(f"{REPO}/review/index.html", "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/review.json":
            return self.send(200, json.dumps(read(f"{OUT}/review.json", []), ensure_ascii=False).encode())
        if path == "/decisions.json":
            return self.send(200, json.dumps(read(f"{OUT}/decisions.json", {}), ensure_ascii=False).encode())
        m = re.fullmatch(r"/thumbs/([0-9a-f]{2}/[0-9a-f]{20}-[0-9m]\.webp)", path)
        if m and os.path.exists(f"{REPO}/docs/thumbs/{m.group(1)}"):
            with open(f"{REPO}/docs/thumbs/{m.group(1)}", "rb") as f:
                return self.send(200, f.read(), "image/webp", "max-age=3600")
        self.send(404, b"{}")

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != "/decide" or self.headers.get_content_type() != "application/json" or not 0 < size < 2_000_000:
            return self.send(400, b"{}")
        try:
            marks = json.loads(self.rfile.read(size))
            assert isinstance(marks, dict) and all(v in ("keep", "remove", None) for v in marks.values())
        except (ValueError, AssertionError):
            return self.send(400, b"{}")
        with LOCK:
            known = {c["p"] for g in read(f"{OUT}/review.json", []) for c in g["cards"]}
            now = read(f"{OUT}/decisions.json", {})
            for p, v in marks.items():
                if v is None:
                    now.pop(p, None)
                elif p in known:
                    now[p] = v
            with open(f"{OUT}/decisions.json.tmp", "w") as f:
                json.dump(now, f, ensure_ascii=False, indent=1)
            os.replace(f"{OUT}/decisions.json.tmp", f"{OUT}/decisions.json")
        self.send(200, b"{}")

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("", 8000), H).serve_forever()
