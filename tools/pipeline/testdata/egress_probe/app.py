"""Network-isolation probe (not a web app under test): on every request it tries to reach
the outside world and reports BLOCKED or REACHED for each target."""
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer

TARGETS = [("1.1.1.1", 80), ("8.8.8.8", 53), ("example.com", 80), ("pypi.org", 443)]


def probe():
    out = []
    for host, port in TARGETS:
        try:
            socket.create_connection((host, port), timeout=3).close()
            out.append(f"REACHED {host}:{port}")
        except OSError as e:
            out.append(f"BLOCKED {host}:{port} ({type(e).__name__})")
    return "\n".join(out)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        data = probe().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


HTTPServer(("0.0.0.0", 8000), H).serve_forever()
