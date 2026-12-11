"""Picture Explainer: local development server.

Serves ./public and POST /api/explain using the same code as the Vercel
function (see core.py). Standard library only.

    python app/server.py          # PORT from env or .env, default 8000
"""
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import core

PUBLIC = Path(__file__).resolve().parent / "public"
PORT = int(os.environ.get("PORT", "8000"))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(PUBLIC), **kw)

    def log_message(self, fmt, *args):  # keep logs short; never log bodies
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def end_headers(self):
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_POST(self):
        if self.path != "/api/explain":
            return core.write_json(self, 404, {"error": "not_found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > core.MAX_BODY:
            return core.write_json(self, 413, {"error": "too_large"})
        body = self.rfile.read(length) if length > 0 else b""
        code, obj = core.handle_explain(body, core.client_ip(self.headers, self.client_address[0]))
        core.write_json(self, code, obj)


if __name__ == "__main__":
    print(f"Picture Explainer on http://localhost:{PORT}  (provider: {core.PROVIDER})")
    if core.PROVIDER == "gemini" and not core.GEMINI_KEY:
        print("WARNING: PROVIDER=gemini but GEMINI_API_KEY is not set.")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
