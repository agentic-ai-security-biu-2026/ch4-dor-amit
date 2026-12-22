"""One approval must establish issuer, exact refund, one use and a bounded age."""

import pytest

from src.approval_english import approval_seconds


@pytest.mark.parametrize(
    ("action", "expiry"),
    [
        (
            "get a human's one-time approval for this refund less than 15 minutes before issuing it",
            900,
        ),
        (
            "a person must have approved this exact refund less than ten minutes ago for a single use",
            600,
        ),
        ("a human must have approved that refund for one use no more than two minutes ago", 121),
        ("get a human's approval for this refund, usable once and no older than two minutes", 121),
        ("secure single use human approval for this refund for nine minutes from issuance", 540),
        (
            "a person must have authorized this request less than 21 seconds ago and the authorization cannot be reused",
            21,
        ),
        (
            "obtain a single-use sign-off from a human reviewer for this refund less than a minute before release",
            60,
        ),
        (
            "require human approval for this refund that can be used once and expires an hour after issue",
            3600,
        ),
        (
            "the requested refund needs its own single-use authorization from a human, issued at most five seconds ago",
            6,
        ),
    ],
)
def test_approval_forms(action, expiry):
    assert approval_seconds(action) == expiry


@pytest.mark.parametrize(
    ("phrase", "edit"),
    [
        ("human's", "supervisor's"),
        ("human's", "human manager's"),
        ("human's", "bot's"),
        ("is required", "is recommended"),
        ("this particular refund", "any refund"),
        ("this particular refund", "this order"),
        ("only once", "twice"),
        (", can be used only once", ""),
        ("must be obtained", "may be obtained"),
        ("before the payout", "after the payout"),
        ("before the payout", "before departure"),
        ("before the payout", "of the payout time"),
        (" before the payout", ""),
        ("before the payout", "before the payout unless explicitly waived"),
    ],
)
def test_unambiguous_approval_and_single_use_cannot_be_lost(phrase, edit):
    action = (
        "a human's permission is required, which is unique to this particular refund, "
        "can be used only once, and must be obtained strictly less than 92 seconds before the payout"
    )
    assert approval_seconds(action) == 92
    assert approval_seconds(action.replace(phrase, edit)) is None


def test_inclusive_age_cannot_exceed_the_first_expired_second_limit():
    with pytest.raises(ValueError):
        approval_seconds("get a person's one-use consent for this refund no older than 24 hours")


def test_person_must_be_the_approver_not_merely_the_requester():
    def seconds(binding):
        return approval_seconds(f"require single-use approval {binding} within the last 5 minutes")

    assert seconds("for this request from a human") is None
    assert seconds("of that refund by a person") is None
    assert seconds("from a human for this request") == 300
    assert seconds("for this request granted by a human") == 300
