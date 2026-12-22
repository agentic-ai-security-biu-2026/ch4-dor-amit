"""Exercise the workbench browser boundary with in-process synthetic requests."""

import json
import socket
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from src import server
from src.demo import SOURCE, audit

HOST = ("Host", "127.0.0.1:8091")
ORIGIN = ("Origin", "http://127.0.0.1:8091")
JSON = ("Content-Type", "application/json")
BODY = json.dumps({"source": SOURCE.read_text()}).encode()
LENGTH = ("Content-Length", str(len(BODY)))


def request(headers, body=BODY, path="/api/replay"):
    """Use a socket pair so no listener, network access or real client is needed."""
    local, peer = socket.socketpair()
    with local, peer, ThreadPoolExecutor(max_workers=1) as worker:
        peer.settimeout(2)
        client = HTTPConnection("127.0.0.1", 8091)
        client.sock = peer
        client.putrequest("GET" if body is None else "POST", path, skip_host=True)
        for key, value in headers:
            client.putheader(key, value)
        lab = SimpleNamespace(server_port=8091)
        handler = worker.submit(server.Workbench, local, ("127.0.0.1", 12345), lab)
        client.endheaders(body)
        peer.shutdown(socket.SHUT_WR)
        response = client.getresponse()
        result = response.status, response.headers, response.read()
        handler.result()
        return result


def test_health_workbench_and_errors_share_privacy_headers():
    for path, expected in [("/healthz", 200), ("/", 200), ("/missing", 404)]:
        status, headers, _ = request([HOST], None, path)
        assert status == expected
        assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert "form-action 'none'" in headers["Content-Security-Policy"]
        assert "Access-Control-Allow-Origin" not in headers
        assert "Python" not in headers["Server"]


@pytest.mark.parametrize("host", ["localhost:8091", HOST[1]])
def test_local_browser_can_replay_and_verify_at_body_limit(host):
    headers = [
        ("Host", host),
        ("Origin", f"http://{host}"),
        ("Sec-Fetch-Site", "same-origin"),
        ("Content-Length", "65536"),
        ("Content-Type", "application/json; charset=UTF-8"),
    ]
    status, _, data = request(headers, BODY.ljust(65536))
    assert status == 200
    bundle = json.loads(data)
    assert audit(bundle) == bundle["head"]


@pytest.mark.parametrize(
    "authority",
    [
        [],
        [HOST, HOST],
        [("Host", "workbench.invalid:8091")],
        [("Host", "localhost:8092")],
        [HOST, ORIGIN, ORIGIN],
        [HOST, ("Origin", "null")],
        [HOST, ("Origin", "http://localhost:8091")],
        [HOST, ("Origin", "http://127.0.0.1:8092")],
        [HOST, ("Sec-Fetch-Site", "cross-site")],
    ],
)
def test_bad_authority_rejected_before_exercises(authority, monkeypatch):
    monkeypatch.setattr(server, "exercise", lambda *_: pytest.fail("Unexpected exercise"))
    assert request([*authority, LENGTH, JSON])[0] == 403
    assert request(authority, None, "/api/source")[0] == 403


@pytest.mark.parametrize(
    "framing",
    [
        [LENGTH, LENGTH, JSON],
        [LENGTH, JSON, JSON],
        [LENGTH, JSON, ("Transfer-Encoding", "chunked")],
        [LENGTH, JSON, ("Content-Encoding", "gzip")],
        [LENGTH, ("Content-Type", "application/json; charset=UTF-16")],
        [LENGTH, ("Content-Type", "text/plain")],
        [JSON],
        [JSON, ("Content-Length", "65537")],
        [JSON, ("Content-Length", f"+{len(BODY)}")],
        [JSON, ("Content-Length", str(len(BODY) + 1))],
    ],
)
def test_ambiguous_or_incomplete_body_never_reaches_exercise(framing, monkeypatch):
    monkeypatch.setattr(server, "exercise", lambda *_: pytest.fail("Unexpected exercise"))
    assert request([HOST, *framing])[0] == 400


def test_non_utf8_json_is_rejected_without_echoing_input():
    data = BODY.decode().encode("utf-16")
    status, _, response = request([HOST, JSON, ("Content-Length", str(len(data)))], data)
    assert status == 400
    assert json.loads(response) == {"error": "Invalid JSON request."}


def test_decline_has_localizable_findings_but_no_policy_or_partial_draft():
    source = SOURCE.read_text().replace("$500", "about $500")
    raw = json.dumps({"source": source}).encode()
    status, _, body = request(
        [HOST, ORIGIN, JSON, ("Content-Length", str(len(raw)))], raw, "/api/suggest"
    )
    assert status == 400
    data = json.loads(body)
    assert set(data) == {"error", "span", "diagnostics"}
    cap, review, route = data["diagnostics"]
    assert cap["status"] == "unresolved" and cap["span"] == data["span"]
    assert review["status"] == route["status"] == "exact"
    assert review["rule"] == "review" and route["operator"] == "original"
    assert not any(line.encode() in body for line in source.splitlines())


def test_connection_budget_and_total_deadline_release_capacity(monkeypatch):
    # Pause worker startup so the accept loop can be tested without sleeps.
    accepted = []
    monkeypatch.setattr(
        ThreadingHTTPServer, "process_request", lambda _, sock, addr: accepted.append(sock)
    )
    now = 0
    monkeypatch.setattr(server, "monotonic", lambda: now)
    active, peer = socket.socketpair()
    extra, refused = socket.socketpair()
    with server.WorkbenchServer(("127.0.0.1", 0), server.Workbench) as lab:
        lab.max_connections = 1
        with active, peer, extra, refused:
            peer.settimeout(1)
            lab.process_request(active, None)
            lab.process_request(extra, None)
            assert accepted == [active] and extra.fileno() == -1
            now = lab.connection_seconds
            lab.service_actions()
            assert peer.recv(1) == b""
            lab.shutdown_request(active)
            lab.process_request(peer, None)
            assert accepted == [active, peer]
            lab.shutdown_request(peer)
