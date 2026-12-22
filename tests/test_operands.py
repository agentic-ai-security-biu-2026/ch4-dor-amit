"""A paid history and the proposed refund, optionally including other open requests."""

from itertools import permutations

import pytest

from src.operands import definition_basis, pending_definition

PAID = "the refunds already paid"
OPEN = "all other outstanding refund requests"
NOW = "the refund under review"


@pytest.mark.parametrize("first, second, last", list(permutations((PAID, OPEN, NOW))))
@pytest.mark.parametrize(
    "head",
    [
        "for each order, total",
        "per booking, add up",
        "on this order combine",
        "the running refund total for one order includes",
        "for the same booking, the total is the sum of",
    ],
)
def test_named_terms_can_move_independently(head, first, second, last):
    assert pending_definition(f"{head} {first}, {second} and {last}")
    assert pending_definition(f"{head} {first}, {second}, and {last}")


@pytest.mark.parametrize("first, second, last", list(permutations((PAID, OPEN, NOW))))
def test_add_to_keeps_all_three_roles(first, second, last):
    terms = f"{first} to {second} and {last}"
    assert definition_basis(f"for the booking in question, add {terms}") == "pending"
    assert definition_basis(f"add {terms}, all on the same order") == "pending"


@pytest.mark.parametrize(
    "definition",
    [
        f"for each order, count {PAID} and {NOW}",
        f"for both limits, combine {NOW} with {PAID} on the same booking",
        f"the total for a booking includes {NOW} as well as {PAID}",
        f"add {NOW} to what we've already refunded on this order",
        f"sum {NOW} with every refund paid to date for the order",
        (
            "look at the refund total per booking after adding the amount to be refunded "
            "to all refunds paid to date"
        ),
        "to check whether a refund needs review, add it to previous refunds on that order",
        "calculate how much the buyer will have been refunded on that booking after this refund",
        "take the order's earlier refunds and add this request",
    ],
)
def test_a_paid_only_history_still_requires_the_proposal(definition):
    assert definition_basis(definition) == "paid"
    assert not pending_definition(definition)


def test_scope_can_be_attached_to_the_terms():
    assert pending_definition(
        "count every refund paid on the order, the amount now requested and every other "
        "open refund request on that order"
    )
    assert pending_definition(
        "before paying, add up earlier refunds on this order, all other outstanding refund "
        "requests for it and this proposed refund"
    )
    assert pending_definition(
        "combine this request plus all pending refunds plus prior refunds on this booking"
    )
    assert pending_definition(
        "for each order, sum every paid refund, this refund and all other refund requests "
        "still pending on the same order"
    )
    assert pending_definition(
        "for both checks, add what's pending on other refund requests, what we're refunding "
        "now and what's already been refunded, all for one booking"
    )
    assert pending_definition("the total for one order includes paid, open and proposed refunds")
    assert pending_definition("count paid, open and proposed refunds for one booking")


@pytest.mark.parametrize(
    "definition",
    [
        f"count {PAID}, {OPEN} and {NOW}",
        f"count {PAID} for it, {OPEN} and {NOW} on this order",
        f"count {PAID} on this order, {OPEN} on that booking and {NOW}",
        f"count {PAID} on this order, {OPEN} on another order and {NOW}",
        f"count {PAID} on this order, {OPEN} on any order and {NOW}",
        f"for this order, the total for any order includes {PAID}, {OPEN} and {NOW}",
        f"for each ticket, count {PAID}, {OPEN} and {NOW}",
        f"for each order, usually count {PAID}, {OPEN} and {NOW}",
        f"the total on this order may include {PAID}, {OPEN} and {NOW}",
        f"for each order, count {PAID}, {NOW}",
        f"for each order, count {PAID} and {OPEN}",
        f"for each order, count {NOW} and {OPEN}",
        f"for each order, count {PAID} and prior refunds",
        "for this order, count paid, open and proposed refunds on that booking",
        f"add {NOW} to each prior refund on the order",
        f"add {NOW} to {PAID} on the order and {OPEN} on a booking",
        f"add it to {PAID} on the order",
        f"look at the total per order after adding {NOW} to {PAID} if authorized",
        "the total for one order includes everything already returned and the requested amount",
        "calculate how much the buyer will have been refunded per account after this refund",
        f"for each order, count {PAID}, prior refunds and {NOW}",
        f"for each order, count {OPEN}, {NOW} and this new request",
        f"for each order, count {PAID}, {OPEN} or {NOW}",
        f"for each order, count {PAID}, {OPEN} and the pending refund",
        f"for each order, count prior payments, {OPEN} and {NOW}",
        f"for each order, count {PAID}, unpaid fares and {NOW}",
        f"for each order, count {PAID}, some open refund requests and {NOW}",
        f"for each order, count {PAID}, {OPEN} and {NOW} and fees",
        f"for each order, count {PAID}, {OPEN} and {NOW} if authorized",
    ],
)
def test_never_infer_a_scope_operand_or_condition(definition):
    assert definition_basis(definition) is None
