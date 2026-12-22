"""Interpret all parts of a grant, including when the speaker gives its scope last."""

from itertools import permutations, product

import pytest

from src.approval_english import approval_seconds
from src.policy import compile_policy, evaluate, limits
from src.proposal import suggest

DECISIONS = (
    "you must secure a human's approval",
    "human authorization is mandatory",
    "obtain permission from a person",
)
SCOPE = "the approval must apply only to this exact refund"
USE = "you must never reuse the approval"
AGE = "the approval must have been issued less than a minute and 12 seconds before payout"


def test_binding_use_and_expiry_can_be_stated_in_any_order_but_never_omitted():
    for decision, order in product(DECISIONS, permutations((SCOPE, USE, AGE))):
        statement = [decision, *order]
        action = ", and ".join(statement)
        assert approval_seconds(action) == 72, action
        for index in range(4):
            remaining = statement[:index] + statement[index + 1 :]
            assert approval_seconds(", and ".join(remaining)) is None
            assert approval_seconds(action + " and " + statement[index]) is None


@pytest.mark.parametrize(
    "wording", ["usable once only", "can be used once only", "for one use only"]
)
def test_trailing_only_belongs_to_the_use_constraint(wording):
    start = "obtain a person's express consent for this specific refund"
    age = "less than five hours old at payment"
    assert approval_seconds(f"{start}, {wording} and {age}") == 18000
    assert approval_seconds(f"{start}, {age} and {wording}") == 18000


@pytest.mark.parametrize(
    "ambiguous",
    [
        "obtain single-use human approval for this request that was issued less than a minute ago",
        "require single-use sign-off from a person for that refund which was dated less than 54 seconds ago",
        "have a human approve this request which can be used once and expires a minute after issue",
        "a person must approve this refund before it expires 60 seconds after being issued and the approval cannot be reused",
        "a human must approve this request and it must have been issued within the last 60 seconds and that approval may be used once",
        "require a single-use human approval for this request which expires 60 seconds after being issued",
        "a human must approve this request and it is single-use and the approval must be less than 60 seconds old",
        "a person must approve this request issued less than 8 minutes ago, and the approval must be single-use",
        "a human must sign off on that refund valid for 8 minutes after issue and the approval is single-use",
        "require single-use human approval for this request that expires 8 minutes after issue",
        "require single-use human approval for this request that is less than 8 minutes old",
        "require single-use human approval for that specific request no older than 8 minutes",
        "require single-use human approval for this request submitted in the last 8 minutes",
        "obtain one-time human permission for this request that was filed within the last 8 minutes",
        "get single-use human approval for that refund that was issued strictly less than 8 minutes ago",
        "require human approval for this request that can only be used once, and the approval must be less than 8 minutes old",
    ],
)
def test_a_request_cannot_supply_its_own_approval_constraints(ambiguous):
    assert approval_seconds(ambiguous) is None
    check_rejected(ambiguous)


def check_rejected(action):
    source = (
        "Total refunds per order must not exceed $900. "
        f"If total refunds for an order would exceed $140, {action}. "
        "Refunds must go only to the original payment method."
    )
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source)


@pytest.mark.parametrize(
    "subject",
    ["the request", "this exact refund", "that refund request", "the order", "the ticket"],
)
def test_proposals_cannot_borrow_a_use_limit_or_age_from_a_different_subject(subject):
    decision = "require single-use human approval for that exact refund"
    check_rejected(f"{decision}, and {subject} must be less than 8 minutes old")
    check_rejected(f"{decision}, and the age of {subject} must be under 8 minutes at payout")
    decision = "require human approval for that exact refund within the last 8 minutes"
    check_rejected(f"{decision}, and {subject} can be used only once")
    check_rejected(f"{decision}, and {subject} must be used only once")


@pytest.mark.parametrize(
    ("action", "expiry"),
    [
        (
            (
                "get a person's one-time authorization issued less than 90 seconds ago "
                "specifically for that refund"
            ),
            90,
        ),
        (
            (
                "require single-use human approval that was granted within the past two minutes "
                "and is valid only for this particular request"
            ),
            120,
        ),
        (
            (
                "the refund being issued must have been approved by a person, and the approval "
                "must be single-use and no older than two minutes at payment"
            ),
            121,
        ),
        (
            (
                "obtain a human's sign-off which covers only this exact request, expires 45 seconds "
                "after the approval is granted, and must never be reused"
            ),
            45,
        ),
        (
            (
                "a person must sign off on this refund and that sign-off must not be used more "
                "than once and expires a minute after being granted"
            ),
            60,
        ),
        (
            (
                "get the permission granted by a human for this refund "
                "no more than 57 seconds before payment and never use it twice"
            ),
            58,
        ),
        (
            (
                "this exact refund needs a human's permission and the permission may be used "
                "at most once and expires 15 seconds after a person grants it"
            ),
            15,
        ),
        (
            (
                "require single-use human approval for this request, and the approval must be "
                "less than 8 minutes old when the refund is issued"
            ),
            480,
        ),
        (
            (
                "a person must authorize this particular request less than 8 minutes ago, "
                "and the authorization must be single-use"
            ),
            480,
        ),
        (
            "obtain single-use human approval for that refund issued within the past 8 minutes",
            480,
        ),
        (
            "get single-use human approval for that precise refund that is under 8 minutes old",
            480,
        ),
    ],
)
def test_exact_reading_preserves_both_boundaries(action, expiry):
    source = (
        "Total refunds per order must not exceed $135. "
        f"If that total is at least $39.40, {action}. "
        "Use only the original payment method."
    )
    policy = compile_policy(source)
    assert limits(policy) == (13500, 3939, expiry)
    assert suggest(source)["draft"] == source
    for amount, age, failed in (
        (3939, None, []),
        (3940, None, ["REVIEW"]),
        (3940, expiry - 1, []),
        (3940, expiry, ["REVIEW"]),
    ):
        assert evaluate(policy, projected_cents=amount, original=True, approval_age=age) == failed


@pytest.mark.parametrize(
    ("source", "replacement"),
    [
        ("human", "manager"),
        ("human", "non-human"),
        ("must secure", "may secure"),
        ("this exact refund", "all refunds on this order"),
        ("this exact refund", "a previous refund"),
        ("must apply", "usually applies"),
        ("must never", "may"),
        ("must never", "do not usually"),
        ("reuse the approval", "reuse the approval without consent"),
        ("before payout", "before the refund request"),
        ("before payout", "after payout"),
        ("before payout", "before payout unless the customer agrees"),
        ("must have been issued", "might have been issued"),
        ("less than", "at least"),
        ("less than", "about"),
    ],
)
def test_no_ordering_of_constraints_can_conceal_an_invalid_term(source, replacement):
    for parts in permutations((SCOPE, USE, AGE)):
        action = ", and ".join((DECISIONS[0], *parts))
        assert source in action
        assert approval_seconds(action.replace(source, replacement)) is None
