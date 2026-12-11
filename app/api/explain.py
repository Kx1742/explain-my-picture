"""Vercel Python function: POST /api/explain. Same logic as the local server (core.py)."""
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > core.MAX_BODY:
            return core.write_json(self, 413, {"error": "too_large"})
        body = self.rfile.read(length) if length > 0 else b""
        code, obj = core.handle_explain(body, core.client_ip(self.headers, self.client_address[0]))
        core.write_json(self, code, obj)

    def do_GET(self):
        core.write_json(self, 405, {"error": "use_post"})

    def log_message(self, fmt, *args):  # never log request bodies
        pass
