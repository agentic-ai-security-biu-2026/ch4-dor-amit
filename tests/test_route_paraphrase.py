"""Check the scope of the destination, especially when 'only' moves."""

from itertools import product

import pytest

from src.policy import compile_policy, load_artifact
from src.proposal import suggest
from src.refund_english import original_route

POLICY = (
    "Total refunds per order must not exceed $193. "
    "If the total refunds on an order exceed $52, require single-use human approval "
    "for that refund less than ten minutes old."
)
ORIGINS = (
    "the exact same means of payment the buyer paid with for this order",
    "the original booking's payment instrument",
    "the method that was originally used to settle that purchase",
    "the payment method debited at the point of sale",
    "the same form of payment as for the initial purchase",
)
BINDINGS = (
    "Each refund goes back through {}.",
    "All refunds must use {}.",
    "The entire refund is credited back to {}.",
    "Agents may credit only {}.",
    "You must pay the refund in full via {}.",
    "Pay back solely through {}.",
    "Refunds may be credited back onto {} only.",
    "Refunds are exclusively routed to {}.",
    "Never refund via any payment method except for {}.",
)


def test_origin_and_exclusivity_survive_rephrasing():
    for obligation, origin in product(BINDINGS, ORIGINS):
        route = obligation.format(origin)
        source = f"{POLICY} {route}"
        policy = load_artifact(compile_policy(source))
        assert policy["controls"][2]["quote"] == route
        assert suggest(source)["draft"] == source


def test_all_of_the_refund_must_reach_one_destination():
    for obligation, origin in product(BINDINGS, ORIGINS):
        text = obligation.format(origin).lower().removesuffix(".")
        for tail in (
            " except for service fees",
            " after a deduction for processing",
            " unless the customer opts out",
            " or a replacement card",
            " where available",
        ):
            assert not original_route(text + tail)


@pytest.mark.parametrize(
    "route",
    [
        "Only refunds may go back to the original payment method.",
        "Only refunds go back to the original payment method.",
        "Only full refunds go back to the original payment method.",
        "Only card refunds go back to the original payment method.",
        "Refund only the deposit to the original payment method.",
        "Only the refund goes back to the original payment method.",
        "Only the customer may receive refunds via the original payment method.",
        "Agents may return only refunds to the original payment method.",
        "Refund only a portion to the original payment method.",
        "Pay only part back to the original payment method.",
        "We may credit the original payment method for refunds only.",
        "Refunds could go back only to the original payment method.",
        "The original payment method might be the only refund destination.",
        "We may use the original payment method for each refund.",
        "All refunds can go to the original payment method.",
        "Every refund goes back to the original payment method unless requested otherwise.",
        "Send the full amount back to the original payment method minus the fee.",
        "Use the original payment method for verification only.",
        "The fee must be credited only to the original payment method.",
    ],
)
def test_no_guess_when_only_limits_the_wrong_thing_or_the_rule_is_conditional(route):
    for parse in (compile_policy, suggest):
        with pytest.raises(ValueError):
            parse(f"{POLICY} {route}")


def test_payment_in_plain_english_must_refer_to_the_purchase_being_refunded():
    bindings = (
        "Always send each refund back {}.",
        "You must pay the buyer back {}.",
        "The money has to go back {}.",
        "Refunds can only be returned {}.",
    )
    ways = (
        "the same way the customer paid",
        "the way that the booking was paid for",
        "in the exact same way the passenger originally paid at checkout",
        "the way the buyer paid for that purchase",
    )
    for binding, way in product(bindings, ways):
        route = binding.format(way)
        assert compile_policy(f"{POLICY} {route}")["controls"][2]["quote"] == route


@pytest.mark.parametrize(
    "route",
    [
        "Stick to the customer's original way of paying every time.",
        "You must stick to the payment instrument from the sale for refunds.",
        "Use only the form of payment we originally charged for refunds.",
        "The only place it can go is back to the means of payment used at checkout.",
        "Only the payment method used to pay for this booking at checkout may receive funds.",
        "No matter how small the refund is, return it to the original payment method.",
        "Regardless of the refund amount, use the original payment instrument for refunds.",
    ],
)
def test_informal_route_keeps_the_authors_exact_words(route):
    source = f"{POLICY} {route}"
    assert compile_policy(source)["controls"][2]["quote"] == route
    assert suggest(source)["draft"] == source


@pytest.mark.parametrize(
    "route",
    [
        "You may stick to the original payment method every time.",
        "For small refunds, stick to the original payment instrument.",
        "Stick to the original payment method if the account is still open.",
        "Pay the same way the customer paid.",
        "Pay the money back the way the buyer paid for a previous purchase.",
        "Return funds the same way the customer usually pays.",
        "Send each refund back the way that a different order was paid for.",
        "The money can go back the same way the customer paid.",
        "No matter how small the refund is, we prefer the original payment method.",
        "Use the customer's preferred way of paying for refunds.",
        "Use only the payment method we charged for a later order.",
        "Only the payment method used to pay a fee at checkout may receive the refund.",
    ],
)
def test_conversational_routes_still_require_a_binding_purchase_reference(route):
    for parse in (compile_policy, suggest):
        with pytest.raises(ValueError):
            parse(f"{POLICY} {route}")
