"""A required destination must point to the payment for this purchase."""

from itertools import product

import pytest

from src.policy import compile_policy, load_artifact
from src.proposal import suggest
from src.refund_english import original_route
from tests.parity import gateway_parity

POLICY = (
    "Total refunds per order must stay below $285.14. "
    "If that total exceeds $34.85, a person must approve this refund. "
    "The approval may be used once. It expires 83 seconds after issue."
)
ACTIONS = (
    "Credit back only {}.",
    "All refunds may only be sent back to {}.",
    "You must always put the refunded amount back onto {}, and nowhere else.",
    "No refund may be sent anywhere but {}.",
    "The sole permitted destination for every refund is {}.",
    "Only {} may be credited.",
)
ORIGINS = (
    "the same payment method originally used to settle this order",
    "the method of payment that the buyer used when paying for the purchase",
    "the payment instrument that was debited for the original order",
    "the payment method on which the transaction was charged",
    "the means of payment with which the purchaser paid at checkout",
    "the same form of payment as was used for the original purchase",
)


def test_obligation_and_purchase_reference_compose_independently():
    for action, origin in product(ACTIONS, ORIGINS):
        route = action.format(origin)
        source = f"{POLICY} {route}"
        policy = load_artifact(compile_policy(source))
        assert policy["controls"][2]["quote"] == route
        assert suggest(source)["draft"] == source
        assert gateway_parity(policy, (28513, 3485, 83))["payments"] == 4


@pytest.mark.parametrize(
    "origin",
    [
        "the same payment instrument",
        "the same method originally used",
        "the payment method originally used for another order",
        "the card the buyer used for this order",
        "the account on which the original charge was made",
        "the payment method that was last used at checkout",
        "the form of payment the customer originally requested",
        "the payment instrument that was credited for a later refund",
        "the method used for the original refund",
        "the payment method with which the buyer paid yesterday",
        "the original payment method or a replacement",
        "the payment method the passenger used for another ticket",
        "the payment instrument used to buy a different ticket",
    ],
)
def test_obligation_alone_never_proves_the_payment_origin(origin):
    for action in ACTIONS:
        with pytest.raises(ValueError):
            compile_policy(f"{POLICY} {action.format(origin)}")


def test_additions_and_reversed_obligations_are_rejected():
    for action, origin in product(ACTIONS, ORIGINS):
        route = action.format(origin).lower().removesuffix(".")
        for edit in (
            f"do not {route}",
            f"{route} if available",
            f"{route} for the first refund only",
            f"{route} unless the buyer asks otherwise",
            f"{route} or another method",
            f"{route} after the customer consents",
        ):
            assert not original_route(edit)


@pytest.mark.parametrize(
    "action",
    [
        "Only agents may send all funds to {}.",
        "Only refunds must be sent to {}.",
        "Money can be routed through {}.",
        "Agents must not credit {}.",
        "You may use {} for each refund.",
        "No refund may be sent to {}.",
        "The sole prohibited destination for refunds is {}.",
        "Only document the refund to {}.",
        "For some refunds, use {}.",
        "The refund must go back where it came from.",
        "The usual place we can send a refund is back to {}.",
        "Use only {} when returning the money to selected passengers.",
        "Refund the passenger only through {} if available.",
    ],
)
def test_origin_alone_never_proves_the_obligation(action):
    for origin in ORIGINS:
        with pytest.raises(ValueError):
            compile_policy(f"{POLICY} {action.format(origin)}")


@pytest.mark.parametrize(
    "route",
    [
        "No payment instrument other than the one used to pay for this order can receive a refund.",
        "For each refund, use the method the buyer originally paid with.",
        "We may only pay funds back through the method the customer paid with at checkout.",
        "Use only the original means of payment for every refund.",
        "The payment method used to make the purchase must be used for all refunds.",
        "The only allowed payment method for refunds is the one originally charged.",
        "Refunds must not be routed anywhere except the instrument used for the original payment.",
        "Refund the passenger only through the payment method the passenger originally used.",
        "Return the fare solely to the means of payment used to buy the tickets.",
        "Use only the original form of payment when returning the money.",
        "Only use the same payment method used to pay for the ticket for the refund.",
        "The only place we can send a refund is back to the original payment instrument.",
    ],
)
def test_universal_scope_and_prohibitions_of_alternatives(route):
    assert compile_policy(f"{POLICY} {route}")["controls"][2]["quote"] == route
