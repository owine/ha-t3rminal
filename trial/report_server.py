"""Show the trial report through ingress, and refuse everyone else."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED = os.environ.get("TRIAL_ALLOW", "172.30.32.2")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] != ALLOWED:
            self.send_error(403)
            return
        with open("/data/report.txt", "rb") as report:
            body = report.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", 7680), Handler).serve_forever()
