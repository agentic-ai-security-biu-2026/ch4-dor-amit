"""Check each required property of the approval even when the sentence is reordered."""

from itertools import product

import pytest

from src.approval_english import approval_seconds

_DECISIONS = (
    "require explicit human approval for this particular refund only",
    "that exact request must be authorized by a person",
    "a human reviewer must expressly approve this one refund",
    "obtain express permission from a person specific to this refund",
    "we need a human's explicit sign-off on this refund",
    "a person must grant explicit authorization for that refund alone",
    "human approval is required for this request",
)
_USES = (
    "the approval is good for one use only",
    "you may use that approval only once",
    "the approval must not be reused",
)
_WINDOWS = (
    ("it must be less than three minutes old when we issue the refund", 180),
    ("it is at most one minute and thirty seconds old at payment", 91),
    ("it is no older than 119 seconds when the money goes out", 120),
    ("the approval was given within the past five minutes", 300),
)


def test_order_of_use_and_expiry_does_not_change_the_boundary():
    for decision, use, (age, ttl) in product(_DECISIONS, _USES, _WINDOWS):
        for first, last in ((use, age), (age, use)):
            action = f"{decision}, and {first} and {last}"
            if first.startswith("it ") and decision in (
                "that exact request must be authorized by a person",
                "a human reviewer must expressly approve this one refund",
            ):
                # No approval noun yet. A comma cannot turn the age of
                # the request into the age of the decision.
                assert approval_seconds(action) is None
                action = f"{decision}, and the approval {first[3:]} and {last}"
            assert approval_seconds(action) == ttl, action
            assert approval_seconds(f"{decision}, and {age}") is None
            assert approval_seconds(f"{decision}, and {use}") is None
            assert approval_seconds(action + " if the traveler agrees") is None


@pytest.mark.parametrize(
    ("action", "ttl"),
    [
        (
            (
                "a person must sign off on this refund with a one-use approval "
                "that expires thirty seconds after it is granted"
            ),
            30,
        ),
        (
            (
                "require a human to sign off explicitly on this refund alone, "
                "with a single-use approval less than seven minutes old at payout"
            ),
            420,
        ),
        (
            (
                "obtain a person's approval for this specific request and check "
                "that the one-time approval is less than 13 seconds old when we pay"
            ),
            13,
        ),
        (
            (
                "require human approval for this refund and use it just once "
                "before it turns a minute old"
            ),
            60,
        ),
        (
            (
                "each refund needs a person's explicit authorization specific to this request, "
                "usable just once and valid only while less than 24 hours old"
            ),
            86400,
        ),
        (
            (
                "a human must grant single-use permission for this refund only, "
                "issued no more than two minutes before the refund"
            ),
            121,
        ),
        (
            (
                "have a human agent sign off on this refund for one use only, "
                "no more than five minutes before you issue it"
            ),
            301,
        ),
        (
            (
                "a real person has to have approved this exact refund less than "
                "ninety seconds before we pay, and the approval cannot be reused"
            ),
            90,
        ),
        (
            (
                "get human approval bound to that particular request, usable just once, "
                "and the approval expires an hour after it was granted"
            ),
            3600,
        ),
    ],
)
def test_use_and_age_can_qualify_an_explicit_grant(action, ttl):
    assert approval_seconds(action) == ttl


@pytest.mark.parametrize(
    ("old", "invalid"),
    [
        ("a human", "someone"),
        ("a human", "an agent"),
        ("a human", "a reviewer"),
        ("a human", "a manager"),
        ("a human", "a human supervisor"),
        ("a human", "two people"),
        ("must", "may"),
        ("approve", "consider"),
        ("this exact refund", "the whole order"),
        ("this exact refund", "this exact refund and every retry"),
        ("one use only", "two uses"),
        ("one use only", "one use each day"),
        ("one use only", "one use or more"),
        ("under", "over"),
        ("under", "at least"),
        ("old at payout", "after payment"),
        ("old at payout", "old when the request enters the queue"),
        ("old at payout", "old at payout unless a manager waives it"),
    ],
)
def test_authority_binding_count_and_time_are_all_mandatory(old, invalid):
    action = (
        "a human must explicitly approve this exact refund, and that approval is good "
        "for one use only and under a minute old at payout"
    )
    assert approval_seconds(action) == 60
    assert approval_seconds(action.replace(old, invalid, 1)) is None


def test_binding_is_independent_of_single_use():
    decision = "obtain a person's explicit approval for this refund only"
    age = "less than four minutes old when the refund is issued"
    assert approval_seconds(f"{decision}, {age}") is None
    assert approval_seconds(f"{decision}, usable once and {age}") == 240
    assert approval_seconds(f"{decision}, usable once and {age} for a single use") is None
    assert approval_seconds(f"{decision}, {age} and no older than 10 minutes") is None
    assert approval_seconds(f"{decision} if it is {age} and usable once") == 240


def test_a_human_issuer_is_distinct_from_a_human_requester():
    start = "get single-use clearance"
    age = "less than a minute before we pay"
    assert approval_seconds(f"{start} from a human reviewer for this refund {age}") == 60
    assert approval_seconds(f"{start} for this refund from a human reviewer {age}") is None
    assert approval_seconds(f"{start} for this request by a person {age}") is None
    assert approval_seconds(f"{start} for this refund issued by a human agent {age}") is None
