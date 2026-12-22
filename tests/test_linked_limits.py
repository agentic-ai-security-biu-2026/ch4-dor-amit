"""A linked limit must preserve the stated purpose, operands, comparisons and evidence."""

import pytest

from src.policy import compile_policy, limits
from src.proposal import ReadingProblem, suggest, verify_proposal
from src.reading import interpret
from tests.parity import gateway_parity

SUM = (
    "Use one total for both checks. For each order, add up this refund, "
    "other open refund requests and all refunds already paid."
)
DECISION = (
    "At $120 or more in total refunds on the order, a person must approve this particular request. "
    "That approval is good for one use and must be under 84 seconds old at payment."
)
ROUTE = "Return funds only to the payment method from the original transaction."
CHOICES = {
    "cap": "inclusive",
    "review": "at_least",
    "total": "pending",
    "age": "under",
    "rules": ["cap"] * 3 + ["review"] * 2 + ["route"],
}


@pytest.mark.parametrize(
    "limit, maximum",
    [
        ("Allow a combined total of up to $272.", 27200),
        ("Stop if that total exceeds $272.", 27200),
        ("Reject totals of $272 or more.", 27199),
    ],
)
def test_one_calculation_drives_both_gateway_decisions(limit, maximum):
    source = f"{SUM}\r\n{limit} {DECISION} {ROUTE}"
    policy = compile_policy(source)
    assert policy["controls"][0]["quote"] == f"{SUM}\r\n{limit}"
    gateway_parity(policy, (maximum, 11999, 84), include_pending=True)
    reading = {**CHOICES, "cap": "inclusive" if maximum == 27200 else "exclusive"}
    for record in (suggest(source), interpret(source, reading)):
        assert verify_proposal(record, record["digest"])["draft"] == source


def test_only_a_complete_order_scope_can_precede_the_definition():
    limit = "Total refunds per order must not exceed $272."
    short = DECISION.replace(" refunds on the order", "")
    assert limits(compile_policy(f"{DECISION} {limit} {ROUTE}")) == (27200, 11999, 84)
    assert limits(compile_policy(f"{limit} {short} {ROUTE}")) == (27200, 11999, 84)
    with pytest.raises(ValueError):
        compile_policy(f"{short} {limit} {ROUTE}")


def test_joining_sentences_does_not_make_a_grouped_price_authoritative():
    cap = f"{SUM} Allow a combined total of up to USD 2,345.00."
    source = f"{cap} {DECISION} {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(source)
    for record in (suggest(source), interpret(source, CHOICES)):
        evidence = record["evidence"]["cap"]
        assert evidence["inferred"] and evidence["quote"] == cap
        assert "$2345.00" in evidence["warning"]
        checked = verify_proposal(record, record["digest"])
        gateway_parity(compile_policy(checked["draft"]), (234500, 11999, 84), include_pending=True)
    with pytest.raises(ReadingProblem) as issue:
        suggest(f"{source} Only on Fridays.")
    assert issue.value.diagnostics[0]["status"] == "unresolved"


@pytest.mark.parametrize("price", ["$1000", "$1,000"])
@pytest.mark.parametrize(
    "definition",
    [
        "Calculate how much the buyer will have been refunded on that booking after this refund.",
        "For each booking, add this refund and each settled refund.",
        "Before paying a refund, add it to all earlier ones on the booking.",
    ],
)
def test_a_separate_paid_only_calculation_cannot_reuse_the_pending_cap(price, definition):
    source = (
        "Count paid, open and proposed refunds for one booking. It must stay below $3000. "
        f"{definition} If that total exceeds {price}, require single-use human approval for "
        f"that exact refund within the last 300 seconds. {ROUTE}"
    )
    reading = dict(CHOICES, cap="exclusive", review="above", rules=CHOICES["rules"][1:])
    for read in (compile_policy, suggest, lambda s: interpret(s, reading)):
        with pytest.raises(ValueError):
            read(source)


@pytest.mark.parametrize(
    "definition",
    [
        "To check whether a refund needs review, add it to all refunds previously paid on that order.",
        SUM.replace("other open refund requests", "some other open refund requests"),
        SUM.replace("all refunds already paid", "all refunds already paid for another order"),
        SUM.replace("this refund", "this refund less fees"),
        "For each order, combine each previous refund with this refund.",
        "For each order, add this refund plus each previous refund.",
        "Calculate how much the passenger will have been refunded on that booking after this refund.",
    ],
)
def test_no_repurposing_or_omitting_qualifications(definition):
    source = f"{definition} Stop if that total exceeds $272. {DECISION} {ROUTE}"
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(source)


@pytest.mark.parametrize(
    "cap",
    [
        "The sum of the current and prior refunds per booking must stay within $164.87.",
        "The sum of previous refunds and the new one must not exceed $164.87 on any order.",
        "No booking may receive more than $164.87 in refunds after adding this request.",
        "We allow at most $164.87 in refunds for an order, including both this refund and past refunds.",
        "Count prior refunds and the current request on an order against a cap of $164.87.",
        "We limit refunds to $164.87 per order. Include prior refunds on that order with this one.",
    ],
)
def test_explicit_pairs_preserve_one_inclusive_cap_for_the_order(cap):
    review = DECISION.replace(
        "At $120 or more in total refunds on the order", "At $120 or above on that calculation"
    )
    source = f"{cap} {review} Only the original form of payment is permitted."
    assert limits(compile_policy(source)) == (16487, 11999, 84)
    assert suggest(source)["draft"] == source
    for changed in (
        source.replace("$164.87", "$164.87 except on weekends"),
        source.replace("on that calculation", "per person"),
        source.replace("permitted.", "permitted unless it is closed."),
    ):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(changed)


def test_a_staff_role_is_visible_but_does_not_create_authorization():
    source = f"Total refunds per order must not exceed $250. {DECISION} {ROUTE}".replace(
        "a person", "someone on staff"
    )
    with pytest.raises(ValueError):
        compile_policy(source)
    record = suggest(source)
    assert record["status"] == "requires_operator_review"
    assert "someone on staff" in record["evidence"]["review"]["warning"]


def test_a_local_addition_and_a_following_denial_share_the_projected_total():
    review = (
        "Calculate the booking total by adding this request to every refund paid to date on the booking. "
        "At $90 or above, a human must approve this exact request. The approval is single-use "
        "and must be less than 92 seconds old at payment."
    )
    cap = "Decline the request outright if that total is greater than $200."
    route = "Use the original form of payment for every refund. No substitutions are allowed."
    source = f"{review} {cap} {route}"
    policy = compile_policy(source)
    assert [rule["quote"] for rule in policy["controls"]] == [cap, review, route]
    gateway_parity(policy, (20000, 8999, 92))
    for change in (
        source.replace("this request to", "a service fee to"),
        source.replace("on the booking", "on another booking"),
        source.replace("At $90", "At about $90"),
        source.replace("outright", "at weekends"),
        source.replace("No substitutions", "Cash substitutions"),
    ):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(change)


def test_a_price_before_the_terms_requires_a_complete_same_order_sum():
    price = "There is a firm ceiling of $430.45 per booking."
    terms = "Include every refund already paid and the one now under consideration."
    source = f"{price} {terms} {DECISION} {ROUTE}"
    assert limits(compile_policy(source)) == (43045, 11999, 84)
    for other in (
        "Include the refund under consideration.",
        "Include previous payments and the new refund.",
        "Include all paid refunds on another order and this refund.",
    ):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(source.replace(terms, other))
