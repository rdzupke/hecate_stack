"""Serves the flight review page and stores the feedback it sends. Standard library only.

GET  /                -> review.html
GET  /api/feedback    -> latest.json (404 until something has been saved)
PUT or POST /api/feedback -> validates, saves latest.json and a timestamped copy
                      (POST takes a form field "data"; the page uses it because some browsers
                      refuse scripted requests through Cloudflare Access but allow navigations)
Nothing else under the staging folder (backups, CSVs, KMLs) is reachable.
"""
import html, json, os, tempfile, time
from urllib.parse import parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STAGING = Path(os.environ.get("STAGING", "/staging"))
FEEDBACK = STAGING / "feedback"
MAX_BYTES = 1_000_000
KEEP = 100


class Handler(BaseHTTPRequestHandler):
    server_version = "review"

    def send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def send_data(self, code, data):
        """Reply to the page's hidden frames. HTML, not JSON, so browsers show it instead of offering a download."""
        text = html.escape(data.decode() if isinstance(data, bytes) else data)
        self.send(code, f"<!doctype html><meta charset=utf-8><title>feedback</title><pre>{text}</pre>".encode(),
                  "text/html; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/review.html"):
            f = STAGING / "review.html"
            if not f.exists():
                return self.send(404)
            saved = FEEDBACK / "latest.json"
            blob = json.dumps(json.loads(saved.read_text())) if saved.exists() else "null"
            page = f.read_text(encoding="utf-8").replace("__SERVER_FEEDBACK__", blob.replace("<", "\\u003c"))
            return self.send(200, page.encode(), "text/html; charset=utf-8")
        if path == "/api/feedback":
            f = FEEDBACK / "latest.json"
            return self.send_data(200, f.read_bytes()) if f.exists() else self.send_data(200, "")
        if path == "/healthz":
            return self.send(200, b"ok", "text/plain")
        self.send(404)

    def do_POST(self):
        self.do_PUT()

    def do_PUT(self):
        print("incoming", self.command, self.path, self.headers.get("Origin"), self.headers.get("Content-Length"), flush=True)
        if self.path.split("?")[0] != "/api/feedback":
            return self.send(404)
        origin = self.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] != self.headers.get("X-Forwarded-Host", self.headers.get("Host", "")):
            print("403 origin", origin, "host", self.headers.get("Host"), "xfh", self.headers.get("X-Forwarded-Host"), flush=True)
            return self.send(403)
        ctype = self.headers.get("Content-Type", "").split(";")[0]
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= MAX_BYTES:
            return self.send(413)
        raw = self.rfile.read(n)
        if ctype == "application/x-www-form-urlencoded":
            raw = (parse_qs(raw.decode("utf-8", "replace")).get("data") or [""])[0].encode()
        elif ctype != "application/json":
            return self.send(415)
        try:
            j = json.loads(raw)
            assert j["kind"] == "airtrail-flight-feedback" and isinstance(j["items"], list)
            assert all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in j["items"])
        except Exception:
            return self.send_data(400, '{"error":"not a feedback file"}')
        FEEDBACK.mkdir(exist_ok=True)
        j["saved_at"] = time.time()
        body = json.dumps(j, indent=2, ensure_ascii=False).encode()
        for name in ("latest.json", time.strftime("autosave-%Y%m%d-%H%M%S.json")):
            fd, tmp = tempfile.mkstemp(dir=FEEDBACK, suffix=".tmp")
            with os.fdopen(fd, "wb") as fh:
                fh.write(body)
            os.chmod(tmp, 0o644)
            os.replace(tmp, FEEDBACK / name)
        for old in sorted(FEEDBACK.glob("autosave-*.json"))[:-KEEP]:
            old.unlink()
        self.send_data(200, json.dumps({"saved_at": j["saved_at"]}))

    def log_message(self, fmt, *args):
        print(self.address_string(), fmt % args, flush=True)


ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
