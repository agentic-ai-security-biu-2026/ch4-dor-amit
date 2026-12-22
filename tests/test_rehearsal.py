"""Operator exercise, CLI race and constrained HTTP contracts for the workbench."""

import http.client
import json
import subprocess
import sys
from http.server import ThreadingHTTPServer
from threading import BoundedSemaphore, BrokenBarrierError, Thread

import pytest

from src import server
from src.demo import audit
from src.rehearsal import rehearse


def test_rehearsal_keeps_the_held_prefix_and_pays_once_on_a_timely_retry():
    pending = rehearse("storm", 0, 30, "")
    receipt = pending["events"][-1]["hash"]
    approved = rehearse("storm", 1, 30, receipt)
    assert approved["events"][:-1] == pending["events"]
    assert approved["events"][-1]["ref"] == receipt
    assert approved["payments"] == pending["payments"]
    assert [p["amount_cents"] for p in approved["payments"]] == [6000]
    timely = rehearse("storm", 3, 299, receipt)
    assert timely["events"][:3] == approved["events"]
    assert timely["events"][3]["approval_age"] == 299
    assert timely["events"][4]["failed"] == ["DUPLICATE"]
    assert [p["amount_cents"] for p in timely["payments"]] == [6000, 5500]
    expired = rehearse("storm", 2, 300, receipt)
    assert expired["events"][-1]["failed"] == ["REVIEW"]
    assert expired["payments"] == pending["payments"]
    with pytest.raises(ValueError):
        rehearse("storm", 3, 300, receipt)
    assert rehearse("storm", 0, 30, "") == pending


def test_review_hash_cannot_cross_cases_and_fresh_approval_cannot_override_cap():
    receipt = rehearse("cap", 0, 30, "")["head"]
    for invalid in ("", "0" * 64, receipt):
        with pytest.raises(ValueError):
            rehearse("storm", 1, 30, invalid)
    run = rehearse("cap", 2, 30, receipt)
    assert [e["at"] for e in run["events"]] == [0, 0, 15, 30]
    assert run["events"][-1]["failed"] == ["CAP"]
    assert [p["amount_cents"] for p in run["payments"]] == [2500]
    assert audit(run) == run["head"]


def test_cli_race_serializes_two_agents_in_either_order():
    raw = subprocess.check_output([sys.executable, "-m", "src", "race", "--json"], timeout=15)
    bundle = json.loads(raw)
    first, second = bundle["events"]
    assert {e["agent"]: e["amount_cents"] for e in (first, second)} == {"east": 5500, "west": 6000}
    assert first["decision"] == "allow" and second["failed"] == ["REVIEW"]
    assert second["before_cents"] == second["after_cents"] == first["amount_cents"]
    (paid,) = bundle["payments"]
    assert paid["agent"] == first["agent"] and paid["amount_cents"] == first["amount_cents"]
    assert audit(bundle) == bundle["head"]


@pytest.fixture(scope="module")
def post():
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Workbench) as lab:
        worker = Thread(target=lab.serve_forever, args=(0.02,), daemon=True)
        worker.start()

        def submit(route, body, status=200):
            client = http.client.HTTPConnection(*lab.server_address, timeout=15)
            try:
                client.request(
                    "POST", "/api/" + route, json.dumps(body), {"Content-Type": "application/json"}
                )
                response = client.getresponse()
                payload = json.loads(response.read())
                assert response.status == status
                if status != 200:
                    assert payload["error"] and set(payload) == {"error"}
                return payload
            finally:
                client.close()

        try:
            yield submit
        finally:
            lab.shutdown()
            worker.join()


def test_http_only_accepts_finite_rehearsals(post):
    start = {"case": "storm", "step": 0, "age": 30, "receipt": ""}
    receipt = post("rehearse", start)["head"]
    replay = post("rehearse", dict(start, step=2, receipt=receipt))
    assert replay["events"][-1]["after_cents"] == 11500
    assert audit(replay) == replay["head"]
    for bad in (
        {"case": []},
        {"db": "ledger"},
        {"step": False},
        {"age": 30.0},
        {"step": -1},
        {"step": 4},
        {"age": 301},
        {"receipt": receipt},
        {"receipt": None},
        {"case": "race", "step": 1},
        {"case": "cap", "age": 299},
    ):
        post("rehearse", start | bad, 400)


def test_http_slot_recovers_after_busy_or_failed_exercise(post, monkeypatch):
    slot = BoundedSemaphore(1)
    monkeypatch.setattr(server, "SLOTS", slot)
    race = {"case": "race", "step": 0, "age": 30, "receipt": ""}
    with slot:
        post("rehearse", race, 503)

    def interrupted(**kwargs):
        raise BrokenBarrierError("internal state")

    with monkeypatch.context() as patch:
        patch.setattr(server, "rehearse", interrupted)
        assert "internal state" not in post("rehearse", race, 503)["error"]
    assert len(post("rehearse", race)["payments"]) == 1
