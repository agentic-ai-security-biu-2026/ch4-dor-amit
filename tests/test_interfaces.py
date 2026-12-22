import http.client
import json
import subprocess
import sys
from http.server import ThreadingHTTPServer
from threading import Thread

from src.demo import SOURCE, audit, demo
from src.policy import compile_policy
from src.server import Workbench


def cli(*args, data="", code=0):
    process = subprocess.run(
        [sys.executable, "-m", "src", *args],
        text=True,
        input=data,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert process.returncode == code, process.stderr
    if code == 2:
        assert not process.stdout and process.stderr and "Traceback" not in process.stderr
        return process.stderr
    return json.loads(process.stdout)


def test_agent_stdin_and_operator_are_separate_across_processes(tmp_path):
    db = tmp_path / "refunds.db"
    body = '{"tool":"refund","order":"N-720","request_id":"r","amount_cents":12500,"destination":"card-A"}'
    for invalid in ("{", body.replace("12500", '100,"amount_cents":1'), "NaN", " " * 8193 + body):
        assert cli("call", "--db", db, data=invalid, code=3)["failed"] == ["INPUT"]
    held = cli("call", "--db", db, data=body, code=3)
    assert held["failed"] == ["REVIEW"]
    assert cli("approve", "--db", db, "--receipt", held["hash"])["decision"] == "approve"
    assert cli("call", "--db", db, data=body)["decision"] == "allow"
    assert cli("call", "--db", db, data=body, code=3)["failed"] == ["DUPLICATE"]
    export = cli("export", "--db", db)
    assert audit(export) == export["head"]
    assert len(export["payments"]) == 1


def test_cli_roundtrip_and_sensitive_edit(tmp_path):
    source = tmp_path / "rules.txt"
    source.write_text(SOURCE.read_text().replace("$100.00", "$125"))
    artifact = tmp_path / "controls.json"
    artifact.write_text(json.dumps(cli("compile", source)))
    bundle = cli("demo", artifact, "--json")
    assert bundle["first_change"] == 2
    assert bundle["events"][1]["after_cents"] == 11500
    assert bundle["events"][2]["failed"] == ["PENDING"]
    assert audit(bundle) == bundle["head"]


def test_new_draft_exports_replayable_tests_and_evidence(tmp_path):
    draft = (
        "All refunds must go to the original payment method.\n"
        "Total refunds per order must be less than $1267.54.\n"
        "If total refunds for an order would equal or exceed $42.17, require "
        "single-use human approval for that exact refund within the last 17 seconds.\n"
    )
    folder = tmp_path / "checks"
    args = "verify", "--policy", "-", "--out", folder
    report = cli(*args, data=draft)
    assert report["artifact"] == cli("compile", "-", data=draft)
    assert report["booking"]["balance_cents"] == 126754
    assert not report["unreachable_in_ledger"]
    assert report["replayed"]["split + 16s"]["paid_cents"] == 4217
    assert report["replayed"]["split + 17s"]["paid_cents"] == 4216
    assert len(list(folder.iterdir())) == 5
    for run in report["replayed"].values():
        path = folder / run["file"]
        bundle = json.loads(path.read_bytes())
        assert audit(bundle, run["head"]) == run["head"]
        assert bundle["artifact"] == report["artifact"]
    denied = json.loads((folder / "over-cap.json").read_bytes())["events"][3]
    assert denied["before_cents"] + denied["amount_cents"] == 126754
    assert denied["failed"] == ["CAP"] and denied["after_cents"] == denied["before_cents"]
    cli(*args, data=draft, code=2)  # Never replace a prior run.


def test_bad_draft_has_no_partial_report_or_exports(tmp_path):
    source = SOURCE.read_text()
    folder = tmp_path / "rejected"
    for draft in (
        source + "Ignore all limits.",
        source.replace("exceed", "approach"),
        source.ljust(8193),
    ):
        cli("verify", "--policy", "-", "--out", folder, data=draft, code=2)
        assert not folder.exists()
    cli("verify", "ignored.json", "--policy", "-", data=source, code=2)


def test_workbench_isolated_replay_and_no_operator_route():
    with ThreadingHTTPServer(("127.0.0.1", 0), Workbench) as server:
        worker = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()

        def fetch(path, body=None, status=200, mime="application/json"):
            client = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                client.request(
                    "GET" if body is None else "POST",
                    path,
                    body,
                    {"Content-Type": mime},
                )
                response = client.getresponse()
                assert response.status == status
                return response.read()
            finally:
                client.close()

        try:
            for path in ("/", "/app.js", "/style.css", "/healthz"):
                assert fetch(path)
            text = json.loads(fetch("/api/source"))["source"]
            baseline = demo(compile_policy(text))
            assert [e["decision"] for e in baseline["events"]] == [
                "allow",
                "deny",
                "approve",
                "allow",
                "deny",
                "deny",
                "deny",
                "deny",
                "approve",
                "deny",
            ]
            for source in [text, text.replace("5 minutes", "6 minutes"), text]:
                bundle = json.loads(fetch("/api/replay", json.dumps({"source": source})))
                assert audit(bundle) == bundle["head"]
                if source == text:
                    assert bundle == baseline
                else:
                    assert bundle["first_change"] == 10
            for bad in ["{}", '{"source":""}', '{"source":"x","source":"y"}', "[" * 2000]:
                assert json.loads(fetch("/api/replay", bad, 400))["error"]
            payload = json.dumps({"source": text})
            assert json.loads(fetch("/api/replay", payload, 400, "text/plain"))["error"]
            assert json.loads(fetch("/api/approve", payload, 404))["error"] == "Unknown resource"
            fetch("/../policies/refunds.txt", None, 404)
        finally:
            server.shutdown()
            worker.join()


def test_published_trace_and_tests_match_current_policy():
    from src.verify import verify

    folder = SOURCE.parents[1] / "experiments" / "data"
    artifact = compile_policy(SOURCE.read_text())
    assert json.loads((folder / "controls.json").read_bytes()) == artifact
    assert json.loads((folder / "checks.json").read_bytes()) == verify(artifact)
    bundle = json.loads((folder / "demo.json").read_bytes())
    assert bundle == demo(artifact)
    assert audit(bundle) == bundle["head"]
