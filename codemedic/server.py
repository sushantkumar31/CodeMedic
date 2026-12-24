"""Loopback workspace for project-owned fixtures."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

from .cli import render_page
from .fixtures import CASES
from .jobs import Jobs


def create_server(port, database):
    jobs = Jobs(database)

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def respond(self, status, body, content_type="application/json"):
            data = json.dumps(body).encode() if content_type == "application/json" else body.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def valid_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.valid_host():
                self.respond(403, {"error": "Invalid Host"})
                return
            path = urlsplit(self.path).path
            if path == "/":
                reports = {name: {"fixture": name} for name in CASES}
                reports.update(jobs.latest())
                self.respond(200, render_page(reports, local=True), "text/html; charset=utf-8")
            elif path == "/api/jobs":
                self.respond(200, jobs.history())
            elif path.startswith("/api/jobs/"):
                job = jobs.get(path.removeprefix("/api/jobs/"))
                self.respond(200 if job else 404, job or {"error": "Unknown job"})
            else:
                self.respond(404, {"error": "Unknown resource"})

        def do_POST(self):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if (not self.valid_host() or self.headers.get("Origin") != origin
                    or self.headers.get("X-CodeMedic-Action") != "run-fixture"
                    or self.headers.get("Content-Length", "0") != "0"
                    or self.headers.get("Transfer-Encoding") is not None):
                self.respond(403, {"error": "Invalid action request"})
                return
            parts = urlsplit(self.path).path.split("/")
            if len(parts) == 4 and parts[:3] == ["", "api", "demo"] and parts[3] in CASES:
                job = jobs.start(parts[3])
                self.respond(202 if job else 409,
                             {"id": job} if job else {"error": "A repair job is already running"})
            elif len(parts) == 5 and parts[:3] == ["", "api", "jobs"] and parts[4] == "cancel":
                accepted = jobs.cancel(parts[3])
                self.respond(202 if accepted else 409,
                             {"status": "cancelling"} if accepted else {"error": "Job is no longer running"})
            else:
                self.respond(404, {"error": "Unknown action"})

    return HTTPServer(("127.0.0.1", port), Handler)


def run_server(port):
    with create_server(port, Path.cwd() / "codemedic.sqlite3") as server:
        print(f"CodeMedic workspace | http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
