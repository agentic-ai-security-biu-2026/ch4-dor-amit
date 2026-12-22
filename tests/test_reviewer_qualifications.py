"""A proposed human approval must preserve evidence of who has to grant it."""

import pytest

from src.demo import SOURCE
from src.policy import compile_policy, limits
from src.proposal import clarify, suggest, verify_proposal
from src.reading import interpret

TEXT = SOURCE.read_text("ascii")
REVIEW = TEXT.splitlines()[1]
READING = {
    "rules": ["cap", "review", "route"],
    "cap": "inclusive",
    "review": "above",
    "age": "under",
    "total": "paid",
}


@pytest.mark.parametrize(
    "grant",
    [
        "human approval by a clerk",
        "human approval by a member of the finance team",
        "human approval from a person in accounting",
        "approval from a person at the finance desk",
        "approval from a human on the finance team",
        "approval from a human, the cashier,",
        "approval from a human clerk",
        "approval from a manager agent",
        "approval from a manager reviewer",
        "human approval signed by the cashier",
        "human approval and a clerk's authorization",
        "human approval and a clerk",
        "clerk approval, then human approval",
        "manager approval and finance officer approval",
        "operator and team lead approval",
        "senior reviewer approval",
        "senior manager approval",
        "human and clerk approval",
        "human clerk approval",
        "human approval of a clerk",
        "reviewer approval",
        "human approval twice",
        "human approval issued only after a call",
        "human approval additionally requiring a meeting",
        "human approval contingent on a supervisor's report",
    ],
)
def test_an_extra_or_unknown_qualification_cannot_disappear(grant):
    source = TEXT.replace("human approval", grant)
    for read in (compile_policy, suggest, lambda s: interpret(s, READING)):
        with pytest.raises(ValueError):
            read(source)
    with pytest.raises(ValueError):
        clarify(source, {"2": REVIEW})


@pytest.mark.parametrize(
    "title",
    [
        "ticket office supervisor",
        "finance team member",
        "member of the finance team",
        "shift supervisor",
        "human manager",
        "station manager",
    ],
)
def test_only_a_single_identified_role_can_be_proposed_with_a_warning(title):
    review = (
        f"If total refunds for an order would exceed $100.00, obtain a {title}'s "
        "one-time approval for that exact refund within the last 5 minutes."
    )
    source = TEXT.replace(REVIEW, review)
    with pytest.raises(ValueError):
        compile_policy(source)
    for record in (suggest(source), interpret(source, READING)):
        evidence = record["evidence"]["review"]
        assert evidence["inferred"] and evidence["quote"] == review
        assert title.removeprefix("human ") in evidence["warning"]
        assert limits(compile_policy(record["draft"])) == (50000, 10000, 300)
        assert verify_proposal(record, record["digest"]) == record


@pytest.mark.parametrize(
    "extra",
    ["after calling the bank", "twice", "with a stamp", "until sunset", "for each leg"],
)
def test_no_hidden_obligation_between_binding_and_time_limit(extra):
    source = TEXT.replace("exact refund within", f"exact refund {extra} within")
    for read in (compile_policy, suggest, lambda s: interpret(s, READING)):
        with pytest.raises(ValueError):
            read(source)
    with pytest.raises(ValueError):
        clarify(source, {"2": REVIEW})
