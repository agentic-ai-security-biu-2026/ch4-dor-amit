"""VOID: a refund before departure invalidates the ticket at the gate."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from src.demo import SOURCE, TICKETS, request
from src.gateway import Gateway, replay_export
from src.policy import compile_policy, compile_ticket_policy, load_ticket_artifact

POLICY = compile_policy(SOURCE.read_text(encoding="utf-8"))
VOID = TICKETS.read_text(encoding="utf-8")
RULE = compile_ticket_policy(VOID)
DEPARTS, FINAL = 100, 200
TRAINS = {"N-720": "T-1", "N-340": "T-1", "N-900": "T-2"}
TIMES = {"T-1": [DEPARTS, FINAL], "T-2": [DEPARTS, FINAL]}


def gateway(now=0, path=":memory:"):
    return Gateway(POLICY, path, clock=lambda: now, tickets=RULE, trains=TRAINS, departures=TIMES)


def test_ticket_rule_keeps_its_quote_and_line_number():
    text = "\r\n\t" + VOID.strip().replace("invalidates", "voids")
    policy = load_ticket_artifact(compile_ticket_policy(text))
    assert [(r["id"], r["line"], r["quote"]) for r in policy["rules"]] == [
        ("VOID", 2, text.splitlines()[1])
    ]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        " ",
        ".",
        "Refunds are always fine.",
        VOID + VOID,
        VOID + "\x00",
        " " * 8192 + VOID,
        VOID.replace("pre-departure ", ""),  # "A refund invalidates the ticket" is too broad
        VOID.replace("invalidates", "may invalidate"),
    ],
)
def test_reject_empty_duplicate_and_ambiguous_clauses(bad):
    with pytest.raises(ValueError):
        compile_ticket_policy(bad)


@pytest.mark.parametrize("line", [True, 1.0, 2])
def test_reject_forged_ticket_policy_even_when_line_equals_one_in_python(line):
    forged = compile_ticket_policy(VOID)
    forged["rules"][0]["line"] = line
    with pytest.raises(ValueError):
        Gateway(POLICY, tickets=forged, trains=TRAINS, departures=TIMES).close()


@pytest.mark.parametrize(
    ("tickets", "trains", "departures"),
    [
        (RULE, None, TIMES),
        (RULE, TRAINS, None),
        (None, TRAINS, TIMES),
        (RULE, {"N-720": "T-1"}, TIMES),
        (RULE, {**TRAINS, "N-900": "train"}, TIMES),
        (RULE, TRAINS, {"T-1": [DEPARTS, FINAL]}),
        (RULE, TRAINS, {**TIMES, "T-2": [FINAL, DEPARTS]}),
        (RULE, TRAINS, {**TIMES, "T-2": [False, FINAL]}),
        (RULE, TRAINS, {**TIMES, "T-2": [-10, FINAL]}),
    ],
)
def test_tickets_need_a_complete_valid_timetable(tickets, trains, departures):
    with pytest.raises(ValueError):
        Gateway(POLICY, tickets=tickets, trains=trains, departures=departures).close()


def test_refund_before_departure_voids_only_the_paid_ticket():
    with closing(gateway(DEPARTS - 1)) as g:
        assert g.call("app", request("r1", 5_000))["decision"] == "allow"
        scan = g.scan("N-720")
        assert scan["decision"] == "deny" and scan["failed"] == ["VOID"]
        assert g.scan("N-340")["decision"] == "record"  # allow: an unrefunded ticket boards
        with pytest.raises(ValueError):
            g.scan("N-000")


def test_refund_after_departure_leaves_the_ticket_as_it_was():
    with closing(gateway(DEPARTS)) as g:
        assert g.call("app", request("r1", 5_000))["decision"] == "allow"
        assert g.scan("N-720")["decision"] == "record"


def test_a_held_refund_does_not_void_the_ticket():
    with closing(gateway()) as g:
        held = g.call("app", request("big", 15_000))
        assert held["failed"] == ["REVIEW"]
        assert g.scan("N-720")["decision"] == "record"


def test_without_the_ticket_rule_a_refunded_ticket_still_scans():
    with closing(Gateway(POLICY, clock=lambda: 0)) as g:
        g.call("app", request("r1", 5_000))
        with pytest.raises(ValueError, match="registered train"):
            g.scan("N-720")


def test_gate_and_refund_on_separate_connections_serialize(tmp_path):
    path = tmp_path / "gate.db"
    ready = Barrier(2, timeout=10)

    def submit(action):
        with closing(gateway(path=path)) as g:
            ready.wait()
            return g.scan("N-720") if action == "scan" else g.call("app", request("r1", 5_000))

    with ThreadPoolExecutor(max_workers=2) as pool:
        scan, refund = pool.map(submit, ("scan", "refund"))
    with closing(gateway(path=path)) as g:
        bundle = g.export()
    assert replay_export(bundle) == bundle["head"]
    assert refund["decision"] == "allow"
    # Whichever writer commits first, the receipts tell the same story as the replay.
    assert scan["failed"] == ([] if scan["seq"] == 1 else ["VOID"])


def test_timetable_and_scans_are_bound_to_the_exported_receipts():
    with closing(gateway()) as g:
        g.call("app", request("r1", 5_000))
        g.scan("N-720")
        bundle = g.export()
    assert replay_export(bundle) == bundle["head"]
    edited = {**bundle, "departures": {**TIMES, "T-1": [0, FINAL]}}
    with pytest.raises(ValueError):
        replay_export(edited)
    bundle["events"][1]["decision"] = "record"
    with pytest.raises(ValueError):
        replay_export(bundle)
