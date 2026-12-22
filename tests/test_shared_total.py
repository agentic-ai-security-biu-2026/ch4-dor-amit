"""A reference needs an established sum, and cannot change its operands."""

import pytest

from src.policy import compile_policy, limits, load_artifact
from src.proposal import ClauseProblem, clarify, suggest, verify_proposal
from src.reading import interpret
from tests.parity import gateway_parity

ROUTE = "Return funds only to the payment method from the original transaction."
ACTION = "a person must approve this particular request"
WINDOW = "That approval is good for one use and must be under 84 seconds old at payment."
OPEN = (
    "For each order, add up this refund, other open refund requests and all refunds already paid."
)
LIMIT = "That figure must stay below $192.50."
TRIGGER = "When that sum, still counting all other open requests, reaches $34"
RULE = f"{TRIGGER}, {ACTION}. {WINDOW}"
CHOICES = {
    "cap": "exclusive",
    "review": "at_least",
    "total": "pending",
    "age": "under",
    "rules": ["cap", "cap", "route", "review", "review"],
}


@pytest.mark.parametrize("join", ["\r\n", " ", "\t"])
def test_other_open_requests_carry_across_a_routing_instruction(join):
    source = join.join([OPEN, LIMIT, ROUTE, RULE])
    policy = load_artifact(compile_policy(source))
    assert policy["controls"][0]["quote"] == OPEN + join + LIMIT
    assert policy["controls"][1]["quote"] == RULE
    counts = gateway_parity(policy, (19249, 3399, 84), include_pending=True)
    assert counts["refund_calls"] == 11
    for record in (suggest(source), interpret(source, CHOICES)):
        assert verify_proposal(record, record["digest"])["draft"] == source
    with pytest.raises(ValueError):
        interpret(source, {**CHOICES, "total": "paid"})


@pytest.mark.parametrize(
    "before, after",
    [
        (OPEN, "Add this refund to previous refunds for this order."),
        (OPEN, "Total the open requests and this refund on this order."),
        ("other open refund requests", "other open refunds on another booking"),
        ("all other open requests", "only large open requests"),
        ("all other open requests", "other open requests for the account"),
        ("That figure", "The ticket price"),
        ("That figure", "That figure excluding cash"),
        ("$192.50.", "$192.50 if the agent agrees."),
        ("under 84 seconds", "under 84 seconds or two days"),
        ("the original transaction", "a later transaction"),
    ],
)
def test_neither_reader_nor_recorded_choice_can_repair_a_different_scope(before, after):
    text = f"{OPEN} {LIMIT} {ROUTE} {RULE}"
    assert text.count(before) == 1
    modified = text.replace(before, after)
    for read in (compile_policy, suggest, lambda s: interpret(s, CHOICES)):
        with pytest.raises(ValueError):
            read(modified)


@pytest.mark.parametrize(
    "limit, cap",
    [
        ("Under no circumstances can that total exceed $299.", 29900),
        ("The maximum allowed for the combined amount is $299.", 29900),
        ("Keep that sum below $299.", 29899),
    ],
)
def test_a_review_may_define_the_order_sum_before_the_limit(limit, cap):
    review = f"For a booking where prior refunds plus this refund exceed $50, {ACTION}. {WINDOW}"
    source = f"{review} {ROUTE} {limit}"
    assert limits(compile_policy(source)) == (cap, 5000, 84)
    assert suggest(source)["draft"] == source
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(f"{limit} {review} {ROUTE}")
        with pytest.raises(ValueError):
            reader(f"{review} {ROUTE} It must stay below $299.")


AMBIGUOUS = (
    "When total refunds per order reach $80, require one-time human approval "
    "for this exact request, under 45 seconds old at payout."
)


def test_approval_age_requires_an_explicit_author_reply_and_remains_auditable():
    source = f"Total refunds per order must not exceed $200. {AMBIGUOUS} {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(source)
    with pytest.raises(ClauseProblem) as problem:
        suggest(source)
    answer = problem.value.diagnostics[1]["approval_age_wording"]
    assert answer == AMBIGUOUS.replace(", under", ", and the approval must be under")
    record = clarify(source, {"2": answer})
    assert verify_proposal(record, record["digest"])["clarification"]["source"] == source
    assert limits(compile_policy(record["draft"])) == (20000, 7999, 45)
    for wrong in (answer.replace("45", "46"), answer.replace("reach", "exceed")):
        with pytest.raises(ValueError):
            clarify(source, {"2": wrong})
    for altered in (" if requested", " or when staff are unavailable", " on night trains"):
        with pytest.raises(ClauseProblem) as problem:
            suggest(source.replace("at payout", "at payout" + altered))
        assert "approval_age_wording" not in problem.value.diagnostics[1]
