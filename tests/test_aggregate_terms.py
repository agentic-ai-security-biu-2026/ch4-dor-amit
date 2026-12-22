"""Combine arithmetic, scope and comparison without inferring missing terms."""

import pytest

from src.refund_english import cap_bound, original_route


@pytest.mark.parametrize(
    "subject",
    [
        "on any booking, the amount now requested and all earlier refunds",
        "the new refund and prior refunds for that order",
        "this booking's refunds to date and the proposed amount",
        "all refunds for this order",
    ],
)
@pytest.mark.parametrize("verb", ["add up to", "total", "come to", "amount to"])
def test_verb_supplies_the_sum(subject, verb):
    assert cap_bound(f"{subject} must {verb} no more than $19.03") == (1903, True)
    assert cap_bound(f"{subject} may {verb} $19.03 at most") == (1903, True)
    assert cap_bound(f"{subject} must {verb} less than $19.03") == (1903, False)
    assert cap_bound(f"{subject} cannot {verb} $19.03 or higher") == (1903, False)
    assert cap_bound(f"{subject} must not exceed $19.03") is None


@pytest.mark.parametrize(
    "subject",
    [
        "the full amount paid back on a booking after this request",
        "the sum of current and past refunds against a given order",
        "refunds for one order, counting the current payment,",
        "that booking's prior refunds plus the refund being issued",
        "the refund you are about to pay added to all refunds made so far on each order",
    ],
)
def test_explicit_total_can_move_past_or_reach_a_limit(subject):
    assert cap_bound(f"keep {subject} below $63.72") == (6372, False)
    assert cap_bound(f"reject any request that would bring {subject} above $63.72") == (6372, True)
    assert cap_bound(f"never pay if {subject} would reach $63.72") == (6372, False)
    assert cap_bound(f"keep {subject} below $63.72 after departure") is None


@pytest.mark.parametrize(
    "addition",
    [
        "add up prior refunds on any booking and the refund you are paying",
        "count every amount previously returned and the new refund for one order together",
        "add this order's previous refunds to the new amount",
    ],
)
def test_following_comparison_must_refer_to_the_same_result(addition):
    assert cap_bound(f"{addition} and refuse the request if the sum exceeds $82") == (8200, True)
    assert cap_bound(f"{addition} then the hard cap is $82") == (8200, True)
    repeated = f"{addition} and the ceiling is $82 and a sum of exactly"
    assert cap_bound(f"{repeated} eighty-two dollars is allowed") == (8200, True)
    assert cap_bound(f"{repeated} $82.01 is allowed") is None
    assert cap_bound(f"{addition} and refuse the request if the fee exceeds $82") is None


@pytest.mark.parametrize(
    "history",
    ["the booking's previous refunds", "what has been refunded for a single order"],
)
def test_embedded_arithmetic_in_a_denial(history):
    condition = f"decline this refund when adding it to {history} would yield"
    assert cap_bound(f"{condition} more than $18.49") == (1849, True)
    assert cap_bound(f"{condition} a total of $18.49 or more") == (1849, False)
    assert cap_bound(f"{condition} less than $18.49") is None
    assert cap_bound(f"{condition} approximately $18.49") is None


@pytest.mark.parametrize(
    "subject",
    [
        "that order's refunds to date",
        "prior and future refunds for each booking together",
        "the sum of new and previous payments for this order",
        "the sum of prior and proposed refunds for each passenger",
        "all refunds for one order, excluding this refund,",
        "each amount already refunded on the order plus this refund",
        "the order's previous refunds plus a pending payment",
        "the current payment added to this order's previous refunds",
    ],
)
def test_ambiguous_or_incomplete_sum(subject):
    assert cap_bound(f"do not pay if {subject} would exceed $34") is None
    assert cap_bound(f"keep {subject} strictly below $34") is None


@pytest.mark.parametrize("command", ["refund only", "pay solely via", "return payment only to"])
def test_direct_instruction_still_requires_an_original_destination(command):
    method = "the payment instrument used at the time of purchase"
    assert original_route(f"{command} {method}")
    assert not original_route(f"never {command} {method}")
    assert not original_route(f"{command} {method} or a voucher")
    assert not original_route(f"{command} the payment method used for a later payment")
