"""Open the charger's web UI without a login popup, e.g. in a browser that can't show one.

Listens on http://localhost:8080 (this machine only) and forwards every
request to the charger at ui-ip from secrets.txt, adding the Basic auth
login from ui-username / ui-password.

Usage:
    python proxy.py [port]      then browse to http://localhost:8080
"""

from __future__ import annotations

import base64
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import importlib.util
from pathlib import Path

# ocular-web.py has a hyphen in its name, so it can't be imported normally.
_spec = importlib.util.spec_from_file_location(
    "ocular_web", Path(__file__).resolve().parent / "ocular-web.py"
)
_ocular_web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ocular_web)
load_secrets, require = _ocular_web.load_secrets, _ocular_web.require

# Headers that belong to one hop, not the whole request.
HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "host", "authorization",
               "proxy-connection", "upgrade", "te", "trailer", "content-length"}


def make_handler(base: str, auth: str):
    class Handler(BaseHTTPRequestHandler):
        def _forward(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
            headers["Authorization"] = auth
            req = urllib.request.Request(base + self.path, body, headers, method=self.command)
            try:
                resp = urllib.request.urlopen(req, timeout=30)
            except urllib.error.HTTPError as err:
                resp = err
            except OSError as err:
                self.send_error(502, f"Charger unreachable: {err}")
                return
            data = resp.read()
            self.send_response(resp.status)
            for k, v in resp.headers.items():
                if k.lower() not in HOP_HEADERS and k.lower() != "www-authenticate":
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = _forward

        def log_message(self, fmt, *args):
            print(f"  {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    return Handler


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    secrets = load_secrets()
    base = f"http://{require(secrets, 'ui-ip')}"
    login = f"{require(secrets, 'ui-username')}:{require(secrets, 'ui-password')}"
    auth = "Basic " + base64.b64encode(login.encode()).decode()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(base, auth))
    print(f"Forwarding http://localhost:{port} -> {base} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
