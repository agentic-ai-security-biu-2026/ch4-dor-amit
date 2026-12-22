"""A cap needs one order, a projected total and an unambiguous last cent."""

from itertools import product

import pytest

from src.demo import SOURCE
from src.policy import compile_policy, limits
from src.proposal import suggest
from src.refund_english import cap_bound

_, REVIEW, ROUTE = SOURCE.read_text(encoding="ascii").splitlines()


@pytest.mark.parametrize(
    "previous", ["each previous refund", "every earlier refund", "each refund already paid"]
)
def test_pairwise_comparisons_are_not_an_order_total(previous):
    # Two prior $50 payments and $30 now meet a $120 limit on each pair,
    # but exceed a $120 limit on the total.
    for term in (f"{previous} combined with this refund", f"this refund plus {previous}"):
        for reader in (compile_policy, suggest):
            with pytest.raises(ValueError):
                reader(f"For each order, {term} must not exceed $120. {REVIEW} {ROUTE}")


@pytest.mark.parametrize(
    ("opening", "subject"),
    [
        ("", "the cumulative refund amount for this booking"),
        ("", "the sum of refunds paid so far on this order and the proposed refund"),
        ("", "the current request combined with what has already been refunded on this order"),
        ("For any order, ", "the total value of this refund and all prior refunds"),
        ("For each booking ", "all earlier refunds plus the pending refund request"),
        ("After adding the new refund to refunds to date on that order, ", "the total"),
        ("Add all earlier refunds for this order to this request, then ", "the new sum"),
    ],
)
def test_boundaries_compose_with_scope_and_command(opening, subject):
    for wording, allowed in (
        ("{} must be $267.38 or less", 26738),
        ("{} must not equal or exceed $267.38", 26737),
        ("cap {} at $267.38", 26738),
        ("keep {} strictly under $267.38", 26737),
        ("never let {} exceed $267.38", 26738),
        ("never let {} reach $267.38 or more", 26737),
    ):
        sentence = opening + wording.format(subject) + "."
        policy = compile_policy(f"{sentence}\n{REVIEW}\n{ROUTE}")
        assert policy["controls"][0]["quote"] == sentence
        assert limits(policy) == (allowed, 10000, 300)


@pytest.mark.parametrize(
    ("sentence", "inclusive"),
    [
        ("the overall refund ceiling per booking is $118.60", True),
        ("the hard limit for each order is $118.60 in total refunds, inclusive", True),
        ("under no circumstances may you pay back more than $118.60 in all per order", True),
        ("we may give back a total of up to $118.60 for the same booking", True),
        ("no booking may receive more than $118.60 in aggregate refunds", True),
        ("never let refunds on that booking total more than $118.60", True),
        ("do not allow refunds on this order to total $118.60 or more", False),
        ("make sure that refunds on one order total less than $118.60", False),
        ("ensure that refunds on that booking come to no more than $118.60", True),
        ("we cannot return as much as $118.60 on one order in total", False),
        ("under no circumstances may a booking's refunds amount to $118.60 or more", False),
        ("total refunds must not exceed $118.60 per booking", True),
        ("keep the projected total refund amount under $118.60 on each order", False),
        ("under no circumstances may total refunds on any one order go over $118.60", True),
        ("under no circumstances can the sum of refunds per booking reach $118.60", False),
        ("all refunds against this order, taken together, must stay within $118.60", True),
        ("the absolute ceiling on refunds for any order is $118.60 in total", True),
        ("the most we may refund across all tickets on one booking is $118.60 in all", True),
        ("we can return up to $118.60 altogether on the same order, never more", True),
        ("across all refunds for a given order, we may pay back no more than $118.60", True),
    ],
)
def test_payment_and_ceiling_wording(sentence, inclusive):
    assert cap_bound(sentence) == (11860, inclusive)
    assert cap_bound(sentence + " unless a manager approves") is None
    assert cap_bound(sentence.replace("order", "passenger").replace("booking", "customer")) is None


def test_scope_and_comparison_cannot_repair_incomplete_arithmetic():
    for subject, limit in product(
        (
            "the pending request",
            "all past refunds",
            "the sum of prior refunds",
            "all prior refunds plus a pending payment",
            "the first refund plus this request",
            "refunds issued so far plus the original fare",
            "this refund plus previous refunds for another booking",
            "this refund plus earlier refunds and fees",
            "the total refunded so far",
            "the total refunded excluding this payment",
            "the total refunded each month",
        ),
        ("{} must not exceed $249", "keep {} below $249", "never let {} reach $249"),
    ):
        assert cap_bound("for each order, " + limit.format(subject)) is None


@pytest.mark.parametrize(
    "clause",
    [
        "the cumulative refund amount per order must not equal $152",
        "the cumulative refund amount per order must be $152 or more",
        "keep the total refund amount per order above $152",
        "for each order, cap the total of prior refunds at $152",
        "the limit per order is $152",
        "we may give back up to $152 per order",
        "we may issue more than $152 in refunds altogether for that order",
        "we cannot issue more than $152 in total per booking",
        "under no circumstances may the refund for this order exceed $152",
        "the limit on refunds against an order is $152",
        "the most we can refund across all tickets is $152 in total",
        "the most we can refund per ticket on any booking is $152 in total",
        "across all refunds for one passenger, we can refund up to $152",
        "across all refunds for this order, we may pay back at least $152",
        "we can refund up to $152 for the order, never more",
    ],
)
def test_no_inverted_limit_or_implicit_sum(clause):
    assert cap_bound(clause) is None
