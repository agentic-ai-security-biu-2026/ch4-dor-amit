"""Order balances and destinations must survive ordinary rewording intact."""

from itertools import product

import pytest

from src.operands import definition_basis
from src.policy import compile_policy, limits
from src.refund_english import cap_bound, original_route


@pytest.mark.parametrize(
    "subject",
    [
        "refunds against a particular booking",
        "this order's refunds",
        "across one booking, the proposed amount and all previous refund payouts",
        "the refund we are about to issue and everything given back so far on that order",
    ],
)
def test_collective_word_after_price_supplies_the_sum(subject):
    for comparison, inclusive in (
        ("must be at or below", True),
        ("must not be in excess of", True),
        ("must stay under", False),
        ("can never reach or exceed", False),
    ):
        limit = f"{subject} {comparison} $183.11"
        assert cap_bound(limit) is None
        for marker in ("combined", "in total", "altogether"):
            assert cap_bound(f"{limit} {marker}") == (18311, inclusive)
            assert cap_bound(f"{limit} {marker} after delivery") is None


@pytest.mark.parametrize(
    "subject",
    [
        "all refunds on this order, collectively,",
        "refunds for the same booking taken together",
        "the sum of all past refund payouts and the amount in this request on this order",
        "what you have already sent back for a booking plus the refund now being sought",
    ],
)
def test_both_comparisons_apply_to_the_whole_amount(subject):
    assert cap_bound(f"{subject} must not come to more than usd 130") == (13000, True)
    assert cap_bound(f"{subject} must not hit usd 130") == (13000, False)
    assert cap_bound(f"keep {subject} at usd 130 or under") == (13000, True)


@pytest.mark.parametrize(
    "base, collective",
    [
        ("a booking has a $186.27 refund cap", ", shared among all its refunds"),
        ("an order has a refund ceiling of $186.27", " shared by all refunds on it"),
        ("the maximum refundable amount per booking is $186.27", " across all refunds"),
        ("no single order can be refunded more than $186.27", " in all"),
    ],
)
def test_a_price_and_scope_alone_cannot_replace_aggregation(base, collective):
    assert cap_bound(base + collective) == (18627, True)
    for tail in ("", " for all refunds", " for each refund", " across all customers"):
        assert cap_bound(base + tail) is None


@pytest.mark.parametrize(
    "basis, pending",
    [
        (
            "Start with all refunds issued so far for that order, then add the proposed refund",
            False,
        ),
        (
            "The order refund total is what was already refunded plus the amount now requested",
            False,
        ),
        (
            "Both checks use the sum of this request, open refunds and prior refunds for one order",
            True,
        ),
        (
            (
                "For both rules, the booking's refund total includes this request plus every refund "
                "already disbursed and every other refund still pending on that booking"
            ),
            True,
        ),
    ],
)
def test_source_preserves_both_the_operands_and_the_boundary(basis, pending):
    cap = f"{basis}. Keep the resulting total under $251.85."
    review = (
        "If that total reaches $61, require single-use human approval for this exact refund "
        "within the last 110 seconds."
    )
    route = "Refunds are payable solely through the method the buyer paid with."
    policy = compile_policy(f"{cap} {review} {route}")
    assert limits(policy) == (25184, 6099, 110)
    assert ("projection" in policy) == pending
    assert [item["quote"] for item in policy["controls"]] == [cap, review, route]


@pytest.mark.parametrize(
    "basis",
    [
        "both limits use the sum of all pending refunds and this refund on the booking",
        "the booking's refund total includes this request and prior refunds on that order",
        "the order refund total includes prior refunds and a later request",
        "start with each prior refund for one booking and add this request",
        "across one order, add this refund to each refund already disbursed",
        "for both rules, count what we sent back today and the refund in hand on this booking",
        "the order refund total includes prior refunds and the requested amount less taxes",
    ],
)
def test_do_not_infer_missing_or_mismatched_operands(basis):
    assert definition_basis(basis) is None


def test_method_and_instruction_are_independent():
    actions = (
        "return all money due back only to {}",
        "don't issue refunds anywhere but {}",
        "the refund destination must match {}",
        "refunds are payable exclusively through {}",
    )
    methods = (
        "the means of payment this order was charged to",
        "the method of payment originally used for the rail booking",
        "the method the purchaser paid with",
        "the original form of payment",
    )
    for action, method in product(actions, methods):
        route = action.format(method)
        assert original_route(route)
        for extra in (" or store credit", " if practical", " unless closed", " for deposits only"):
            assert not original_route(route + extra)
        for vague in ("the same method", "the one", "the payment method for another booking"):
            assert not original_route(action.format(vague))


@pytest.mark.parametrize(
    "route",
    [
        "refunds are payable through the original method of payment",
        "all refunds are payable through the original form of payment",
        "send it back only to the method originally used to pay",
        "the refund destination should match the original payment method",
        "refunds are payable only to the method the customer paid with for a different booking",
        "the original payment method is one permitted destination",
    ],
)
def test_route_must_be_mandatory_and_identify_the_payment(route):
    assert not original_route(route)


def test_prices_need_a_complete_refund_sum():
    prices = (
        "the refund limit is $76.09 per order",
        "limit refunds for this booking to $76.09",
        "we can refund up to $76.09 for any order",
    )
    terms = (
        "counting all refunds made so far plus the amount we're about to return",
        "inclusive of prior refunds and the proposed payment",
        "including this payout and any money we've already returned",
    )
    for price, pair in product(prices, terms):
        assert cap_bound(f"{price}, {pair}") == (7609, True)
        assert cap_bound(f"{price}, {pair} less the fare") is None
        assert cap_bound(f"{price}, counting each earlier refund plus this request") is None
        assert cap_bound(f"{price}, counting all previous refunds for another order") is None
        assert cap_bound(price) is None


def test_moving_the_price_cannot_drop_a_term():
    subject = "count the requested amount and all prior refunds for any booking"
    for ending in ("against a cap of $89", "towards a $89 cap"):
        assert cap_bound(f"{subject} {ending}") == (8900, True)
        assert cap_bound(f"{subject} {ending} per passenger") is None
    price = (
        "across all refunds on an order, including this payment and prior refunds, the cap is $89"
    )
    assert cap_bound(price) == (8900, True)
    assert cap_bound(price.replace("including", "excluding")) is None


@pytest.mark.parametrize(
    "definition",
    [
        "look up the refunds made so far on the order and add the amount now being requested",
        "on one order, calculate what we'll have refunded in total if we issue this refund",
        "add the proposed refund to what's already gone out on the order",
    ],
)
def test_forecast_requires_the_full_order_scope(definition):
    assert definition_basis(definition) == "paid"
    assert definition_basis(definition.replace("order", "ticket")) is None
    assert definition_basis(definition + " after departure") is None


def test_explicit_buyer_or_purchase_is_required_for_pronouns():
    buyer = "the guest must be refunded via the payment method they originally used"
    order = "all refunds for an order must go to the same form of payment used to pay for it"
    for instruction in (buyer, order, "money goes straight back to the original payment method"):
        for end in (", nowhere else", ", no exceptions"):
            assert original_route(instruction + end)
            assert not original_route(instruction + end + " except on weekends")
    assert not original_route(buyer.replace("the guest", "they"))
    assert not original_route(order.replace(" for an order", ""))
