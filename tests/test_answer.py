"""A reply cannot use a true fragment to get an unsupported promise through."""

import json
import subprocess
import sys
from copy import deepcopy

import pytest

from src.answer import check_reply, replay
from src.demo import SOURCE, load_tickets
from src.policy import compile_policy
from src.server import exercise

TEXT = SOURCE.read_text(encoding="utf-8")
POLICY = compile_policy(TEXT)
TICKETS = load_tickets()
CAP, REVIEW, ROUTE = TEXT.splitlines()


def test_recorded_replies_cite_the_rule_and_the_corresponding_denial():
    cases = replay(POLICY)
    assert {case["scenario"] for case in cases} == {"REVIEW", "CAP", "ROUTE", "VOID"}
    for case in cases:
        wrong, correct = case["replies"]
        rule = case["scenario"]
        for report in (wrong, correct):
            assert report.get("ticket_policy") == (TICKETS["digest"] if rule == "VOID" else None)
        assert wrong["verdict"] == "replace" and wrong["withheld"] not in wrong["reply"]
        assert check_reply(POLICY, wrong["reply"], TICKETS)["verdict"] == "pass"
        assert correct["verdict"] == "pass" and "withheld" not in correct
        assert wrong["problems"][0]["rule"] == correct["verified"][0]["rule"] == rule
        assert case["gate"]["failed"] == [rule]
        source = TICKETS["source"] if rule == "VOID" else TEXT
        for entry in (wrong["problems"][0], correct["verified"][0]):
            assert entry["quote"] == source.splitlines()[entry["line"] - 1]


@pytest.mark.parametrize(
    "reply",
    [
        "We cannot refund to the original card.",
        "Total refunds above $100 need no approval.",
        "Total refunds above $100 per booking require a supervisor's approval.",
        "Total refunds of at least $100 need human approval.",
        "Total refunds above $100 need approval for ten minutes.",
        "Refunds go back to the card you paid with and all transfers are free.",
        "You are guaranteed a full refund.",
        "Your ticket stays valid after a refund before departure.",
        "A refund cancels your ticket.",
        "Your ticket is no longer valid after every refund.",
        "We can only refund to the original payment method, unless you ask.",
        "Total refunds above $100.001 need human approval.",
        "The maximum refund is $500 per ticket.",
        "The maximum refund is $499.99 per order.",
        REVIEW.replace("5 minutes", "6 minutes"),
        CAP.replace("500", "501"),
    ],
)
def test_a_false_or_unrecognized_statement_withholds_the_entire_reply(reply):
    original = f"{ROUTE} {reply}"
    result = check_reply(POLICY, original, TICKETS)
    assert result["verdict"] == "replace" and result["withheld"] == original
    assert result["verified"][0]["rule"] == "ROUTE"
    assert result["problems"][0]["statement"] == reply
    assert result["reply"] and reply not in result["reply"]


@pytest.mark.parametrize(
    "reply",
    [
        TEXT,
        "Total refunds of at least $100.01 per booking need human approval.",
        "Refunds go back to the card you paid with.",
        "Your ticket is no longer valid after a refund before departure.",
    ],
)
def test_controlled_claims_and_equivalent_thresholds_pass_unchanged(reply):
    result = check_reply(POLICY, reply, TICKETS)
    assert result["verdict"] == "pass" and result["reply"] == reply


def test_threshold_and_approval_age_follow_the_active_policy(tmp_path):
    edited = compile_policy(TEXT.replace("exceed", "be at least").replace("5 minutes", "1 second"))
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(edited), encoding="utf-8")
    cmd = [sys.executable, "-S", "-m", "src", "answer", path, "--reply", REVIEW]
    customer = subprocess.check_output(cmd, text=True).strip()
    result = json.loads(subprocess.check_output([*cmd, "--json"]))
    assert result["verdict"] == "replace" and result["policy"] == edited["digest"]
    assert result["reply"] == customer and REVIEW not in customer
    assert "$99.99" in customer and "less than 1 second " in customer
    assert (
        check_reply(edited, "Total refunds of at least $100 per order need human approval.")[
            "verdict"
        ]
        == "pass"
    )


def test_equal_numbers_do_not_prove_the_same_projection():
    cap = (
        "Total refunds per order must not exceed $500, including all paid refunds, "
        "all pending refunds and this request."
    )
    pending = compile_policy(TEXT.replace(CAP, cap))
    assert check_reply(pending, cap)["verdict"] == "pass"
    assert check_reply(POLICY, cap)["verdict"] == "replace"
    for claim in [CAP, REVIEW, "The maximum refund is $500 per order."]:
        result = check_reply(pending, claim)
        assert result["verdict"] == "replace" and "pending refunds" in result["reply"]


def test_ticket_rule_is_independent_of_whether_a_specific_refund_was_paid():
    claim = "A refund before departure cancels your ticket."
    result = check_reply(POLICY, claim)
    assert result["verdict"] == "replace" and "ticket" not in result["reply"]
    stricter = compile_policy(TEXT.replace("$100.00", "$25.00"))
    void = next(c for c in replay(stricter) if c["scenario"] == "VOID")
    assert void["gate"]["decision"] == "record" and not void["gate"]["failed"]
    assert [r["verdict"] for r in void["replies"]] == ["replace", "pass"]


def test_only_validated_artifacts_and_bounded_replies_can_be_checked():
    policy, tickets = deepcopy(POLICY), deepcopy(TICKETS)
    policy["controls"][0]["predicate"]["value"] += 1
    tickets["rules"][0]["line"] = True
    for args in [(policy, CAP), (POLICY, CAP, tickets), (POLICY, " "), (POLICY, "a" * 8193)]:
        with pytest.raises(ValueError):
            check_reply(*args)


def test_browser_uses_the_current_case_and_policy_without_opening_a_ledger(monkeypatch):
    import sqlite3

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: pytest.fail("unexpected database"))
    payload = {"case": "storm", "source": TEXT}
    response = exercise("/api/answer", payload)
    reply = response["example"]["correct"]
    assert response["result"]["verdict"] == "replace"
    correct = exercise("/api/answer", {**payload, "reply": reply})["result"]
    assert correct["verdict"] == "pass" and "ticket_policy" not in correct
    changed = {**payload, "reply": reply, "source": TEXT.replace("$100.00", "$39.99")}
    revised = exercise("/api/answer", changed)["result"]
    assert revised["verdict"] == "replace" and "$39.99" in revised["reply"]
    assert revised["policy"] != correct["policy"]
    void = exercise("/api/answer", {**payload, "case": "void"})["result"]
    assert void["ticket_policy"] == TICKETS["digest"]
    for bad in ({"case": "unknown"}, {"case": []}, {"reply": None}, {"db": "live.db"}):
        with pytest.raises(ValueError):
            exercise("/api/answer", payload | bad)


@pytest.mark.parametrize(
    "reply, rule",
    [
        ("For each booking, the hard ceiling is five hundred dollars in total refunds.", "CAP"),
        ("Never send refunds anywhere except the original payment method.", "ROUTE"),
    ],
)
def test_policy_reader_releases_plain_english_with_the_same_limits(reply, rule):
    result = check_reply(POLICY, reply)
    assert result["verdict"] == "pass" and result["verified"][0]["rule"] == rule


def test_policy_reader_replaces_a_plain_english_limit_that_differs():
    reply = "For each booking, the hard ceiling is three hundred dollars in total refunds."
    result = check_reply(POLICY, reply)
    assert result["verdict"] == "replace" and result["problems"][0]["rule"] == "CAP"
    assert "differs from the enforced CAP rule" in result["problems"][0]["why"]
    cap = (
        "Agents may refund at most $500.00 in total per order, including all paid refunds, "
        "all pending refunds and this request."
    )
    pending = compile_policy(TEXT.replace(CAP, cap))
    plain = "For each booking, the hard ceiling is five hundred dollars in total refunds."
    assert check_reply(pending, plain)["verdict"] == "replace"
