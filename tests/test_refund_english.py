"""One order, all instalments, and the original destination must remain explicit."""

import re

import pytest

from src.refund_english import _TOTAL, cap_bound, original_route


@pytest.mark.parametrize(
    "subject",
    [
        "the same order's combined refunds",
        "the cumulative amount refunded against any one order",
        "all refunds for a given order together",
        "the total amount of all refunds for that order, including the new refund,",
        "the projected refund total on this order including this refund",
        "the running total of refunds against each order",
    ],
)
def test_common_subject_and_cap_equality(subject):
    assert re.fullmatch(_TOTAL, subject)
    assert cap_bound(f"{subject} must not exceed usd 31.18") == (3118, True)
    assert cap_bound(f"{subject} must not reach usd 31.18") == (3118, False)
    assert cap_bound(f"keep {subject} strictly below ninety dollars") == (9000, False)


@pytest.mark.parametrize("scope", ["on the same order", "for each order", "per order"])
def test_position_of_amount_preserves_scope_and_direction(scope):
    assert cap_bound(f"never refund more than $16.3 in total {scope}") == (1630, True)
    assert cap_bound(f"cap combined refunds at $16.3 {scope}") == (1630, True)
    assert cap_bound(f"never let refunds {scope} add up to $16.3 or more") == (1630, False)
    assert cap_bound(f"never let refunds {scope} add up to more than $16.3") == (1630, True)


@pytest.mark.parametrize(
    "sentence",
    [
        "the refund for that order must stay below $200",
        "all refunds on the same order must not exceed $200",
        "each refund for an order must not exceed $200",
        "cap refunds at $200 per order",
        "never refund more than $200 in total per refund",
        "never refund more than $200 in total per customer",
        "total refunds for the same order, excluding this refund, must not exceed $200",
        "the total refunded for this order must be at least $200",
        "keep total refunds for this order below $200 until tomorrow",
        "the order's total refunded must not be below $200",
    ],
)
def test_cap_rejects_partial_scope_and_reversed_directions(sentence):
    assert cap_bound(sentence) is None


@pytest.mark.parametrize(
    "route",
    [
        "return funds only to the original form of payment",
        "refunds must be processed using the original payment method used for the purchase",
        "credit the original payment method exclusively",
        "pay refunds exclusively through the method of payment originally charged",
        "only the payment method used to pay for that order may receive a refund",
        "the payment method the customer originally used is the only permitted destination",
    ],
)
def test_destination_accepts_whole_affirmative_rules_only(route):
    assert original_route(route)
    assert not original_route("do not " + route)
    assert not original_route(route + " or the latest card")
    assert not original_route(route + " unless otherwise requested")


@pytest.mark.parametrize(
    "route",
    [
        "refunds may go to the original payment method",
        "only agents may refund only to the original payment method",
        "only refunds must go to the original payment method",
        "we use the original payment method",
        "refunds must be processed using the customer's preferred payment method",
        "pay every refund to the same payment method",
        "use the original payment method for the next refund only",
        "use the payment method used for a different order",
        "send every refund to the most recently used payment method",
    ],
)
def test_destination_needs_a_required_original_route(route):
    assert not original_route(route)
