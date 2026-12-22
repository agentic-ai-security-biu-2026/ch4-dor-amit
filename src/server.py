"""Loopback workbench. Every POST gets its own disposable ledger."""

import re
import socket
import sqlite3
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, BrokenBarrierError, Lock
from time import monotonic

from .demo import SOURCE, demo
from .io_utils import canonical, decode
from .policy import compile_policy
from .proposal import ReadingProblem, clarify, suggest
from .rehearsal import rehearse
from .verify import verify

WEB = Path(__file__).with_name("web")
FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/lab.js": ("lab.js", "text/javascript"),
    "/lab.css": ("lab.css", "text/css"),
    "/style.css": ("style.css", "text/css"),
}


# Bounded exercises. Keep persistent operator commands and model access off HTTP.
ROUTES = {
    "/api/replay": ({"source"}, {"source", "case"}),
    "/api/answer": ({"source", "case"}, {"source", "case", "reply"}),
    "/api/suggest": ({"source"},),
    "/api/clarify": ({"source", "answers"},),
    "/api/verify": ({"source"},),
    "/api/rehearse": ({"case", "step", "age", "receipt"},),
}
SLOTS = BoundedSemaphore(2)


def exercise(path, data):
    if type(data) is not dict or set(data) not in ROUTES[path]:
        raise ValueError("Unexpected exercise fields.")
    if path == "/api/suggest":
        return suggest(data["source"])
    if path == "/api/clarify":
        return clarify(**data)
    if path == "/api/rehearse":
        return rehearse(**data)
    artifact = compile_policy(data["source"])
    if path == "/api/answer":
        from .answer import check_reply, examples
        from .demo import load_tickets

        case = data["case"]
        if type(case) is not str or not (example := examples().get(case)):
            raise ValueError("No reply exercise for this case.")
        tickets = load_tickets() if case == "void" else None
        result = check_reply(artifact, data.get("reply", example["wrong"]), tickets)
        return {"example": example, "result": result}
    if path == "/api/verify":
        return verify(artifact, include_ledgers=True)
    return demo(artifact, data.get("case", "storm"))


class WorkbenchServer(ThreadingHTTPServer):
    """Limit open connections before allocating threads, including idle browser sockets."""

    max_connections = 16
    connection_seconds = 15

    def __init__(self, address, handler):
        self._deadlines = {}
        self._lock = Lock()
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        with self._lock:
            if len(self._deadlines) >= self.max_connections:
                return super().shutdown_request(request)
            self._deadlines[request] = monotonic() + self.connection_seconds
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        with self._lock:
            self._deadlines.pop(request, None)
        super().shutdown_request(request)

    def service_actions(self):
        # The accept loop also bounds socket lifetime if a peer never goes fully idle.
        now = monotonic()
        with self._lock:
            expired = [sock for sock, deadline in self._deadlines.items() if now >= deadline]
        for sock in expired:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


class Workbench(BaseHTTPRequestHandler):
    timeout = 5

    def handle(self):
        with suppress(ConnectionError):
            super().handle()

    def version_string(self):
        return "Switchyard"

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        # Local CLI clients and the container health check do not send Origin.
        port = self.server.server_port
        suffix = "" if port == 80 else f":{port}"
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        sites = self.headers.get_all("Sec-Fetch-Site", [])
        if (
            len(hosts) != 1
            or hosts[0].lower() not in {f"127.0.0.1{suffix}", f"localhost{suffix}"}
            or (origins and origins != [f"http://{hosts[0].lower()}"])
            or (self.path.startswith("/api/") and sites and sites != ["same-origin"])
        ):
            self.send(403, {"error": "Use the local workbench origin."})
            return False
        if self.headers.defects or any(
            key in self.headers for key in ("Transfer-Encoding", "Content-Encoding", "Expect")
        ):
            self.send(400, {"error": "Unsupported request framing."})
            return False
        return True

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; "
            "form-action 'none'; frame-src 'none'; worker-src 'none'",
        )
        super().end_headers()

    def send(self, code: int, data: dict | list | bytes, mime: str = "application/json") -> None:
        body = data if isinstance(data, bytes) else canonical(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path in FILES:
            name, mime = FILES[self.path]
            self.send(200, (WEB / name).read_bytes(), mime)
        elif self.path == "/api/source":
            self.send(200, {"source": SOURCE.read_text(encoding="utf-8")})
        elif self.path == "/healthz":
            self.send(200, {"ok": True})
        else:
            self.send(404, {"error": "Unknown resource"})

    def do_POST(self) -> None:
        lengths = self.headers.get_all("Content-Length", [])
        length = 0
        if len(lengths) == 1 and re.fullmatch(r"[1-9][0-9]{0,4}", lengths[0]):
            length = int(lengths[0])
        # Unread POST data can reset the socket on Windows before the client receives a 4xx.
        body = self.rfile.read(length) if 0 < length <= 65536 else b""
        if self.path not in ROUTES:
            self.send(404, {"error": "Unknown resource"})
            return
        if (
            not 0 < length <= 65536
            or len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/json"
            or self.headers.get_content_charset("utf-8") != "utf-8"
        ):
            self.send(400, {"error": "Expected UTF-8 JSON of at most 64 KiB."})
            return
        if len(body) != length:
            self.send(400, {"error": "Incomplete request body."})
            return
        try:
            obj = decode(body.decode("utf-8"))
        except ValueError:
            self.send(400, {"error": "Invalid JSON request."})
            return
        try:
            if not SLOTS.acquire(blocking=False):
                self.send(503, {"error": "The lab is busy. Please retry."})
                return
            try:
                result = exercise(self.path, obj)
            finally:
                SLOTS.release()
            self.send(200, result)
        except (sqlite3.Error, BrokenBarrierError, OSError):
            self.send(503, {"error": "Could not open or complete the temporary exercise."})
        except ReadingProblem as error:
            self.send(
                400, {"error": str(error), "span": error.span, "diagnostics": error.diagnostics}
            )
        except ValueError as error:
            self.send(400, {"error": str(error)})

    def log_message(self, *args) -> None:
        pass  # Don't retain browser paths or headers.


def serve(host: str = "127.0.0.1", port: int = 8091) -> None:
    with WorkbenchServer((host, port), Workbench) as server:
        print(f"Switchyard lab on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
