"""A refund's age and an agent's usage count cannot stand in for a grant's limits."""

import pytest

from src.approval_english import approval_seconds
from src.policy import compile_policy, limits
from src.proposal import suggest


def policy(action):
    return (
        "Total refunds per order must not exceed $150. "
        f"If total refunds on an order exceed $60, {action}. "
        "Refund only to the original payment method."
    )


def reject(action):
    assert approval_seconds(action) is None
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(policy(action))


@pytest.mark.parametrize(
    "decision",
    [
        "a human must approve this request",
        "this refund has to be authorized by a person",
        "this refund request requires a human to sign off",
    ],
)
@pytest.mark.parametrize(
    "condition",
    [
        "provided it is less than ten minutes old",
        "only when it is less than ten minutes old",
        "before it turns ten minutes old",
        "before it is ten minutes old",
        "before it lapses after ten minutes",
        "before it becomes invalid after ten minutes",
        "and at payout it may be no older than ten minutes",
        "dated within the past ten minutes",
    ],
)
def test_a_later_approval_noun_does_not_resolve_an_earlier_age(decision, condition):
    reject(f"{decision}, {condition} and the approval is single-use")


@pytest.mark.parametrize(
    "age",
    ["dated under ten minutes ago", "must be under ten minutes old", "lapses after ten minutes"],
)
def test_a_conjunction_does_not_give_the_age_a_subject(age):
    reject(f"a human must approve this refund for one use, and {age}")


@pytest.mark.parametrize("separator", [" ", ", "])
@pytest.mark.parametrize("condition", ["only if", "only when", "provided", "while"])
def test_a_condition_on_the_review_requirement_is_not_an_expiry(separator, condition):
    decision = "this refund request requires single-use human approval"
    reject(f"{decision}{separator}{condition} it is less than ten minutes old")
    assert approval_seconds(f"{decision}, dated less than ten minutes ago") == 600


@pytest.mark.parametrize("subject", ["this refund", "that request", "the ticket"])
def test_a_date_must_belong_to_the_grant(subject):
    reject(
        f"require single-use human approval for this refund, and {subject} dated under 1 minute ago"
    )
    reject(f"require single-use human approval for {subject}, dated within the last ten minutes")


@pytest.mark.parametrize("count", ["once by each agent", "only once for every desk", "once each"])
def test_a_count_per_actor_permits_reuse(count):
    reject(
        "a person must sign off on this refund, and the approval "
        f"may be used {count} and expires after ten minutes"
    )


@pytest.mark.parametrize("use", ["use it once", "never reuse it", "it may be used only once"])
def test_an_implicit_count_is_ambiguous_until_the_approval_is_named(use):
    reject(f"a person must approve this refund and {use} and the approval lapses after 90 seconds")
    assert (
        approval_seconds(
            f"a person must approve this refund and the approval lapses after 90 seconds and {use}"
        )
        == 90
    )


@pytest.mark.parametrize(
    "action, expiry",
    [
        (
            "obtain one-use human consent for that exact refund, dated at most 45 seconds before payout",
            46,
        ),
        (
            (
                "a human must approve this request before it is paid, and the approval is "
                "single-use and becomes invalid after ten minutes"
            ),
            600,
        ),
        (
            (
                "this particular refund must be approved by a person. Approval cannot be reused. "
                "It must have been dated no more than 45 seconds before payment"
            ),
            46,
        ),
        (
            (
                "a person must sign off on this refund on a single-use basis. "
                "The sign-off must be less than two minutes old at payout"
            ),
            120,
        ),
        (
            (
                "a human must approve the refund now being made. The approval is spent after one use "
                "and may be no older than 9 minutes when we issue payment"
            ),
            541,
        ),
        (
            (
                "obtain a person's permission good for this refund alone, usable once. "
                "That permission must expire 90 seconds after it is given and must still be valid when we pay"
            ),
            90,
        ),
        (
            (
                "a human must authorize the refund now being processed. Use the authorization "
                "once only and release payment while it is under 80 seconds old"
            ),
            80,
        ),
    ],
)
def test_a_named_grant_can_have_a_use_limit_and_an_expiry(action, expiry):
    source = policy(action)
    assert limits(compile_policy(source)) == (15000, 6000, expiry)
    assert suggest(source)["draft"] == source


@pytest.mark.parametrize(
    "use",
    [
        "use their approval once at most",
        "honour this approval only once",
        "accept the approval once only",
    ],
)
@pytest.mark.parametrize(
    "window, expiry",
    [
        (" and only when its age at payment is at most 90 seconds", 91),
        (" and only if its age when we pay is under a minute and 30 seconds", 90),
        (". At payout, it may be up to and including 90 seconds old", 91),
        (". It must be a minute and 30 seconds old or less when funds are released", 91),
        (". Reject it if it is more than 90 seconds old at payout", 91),
        (". Reject it if it is at least 90 seconds old at payout", 90),
        (". It expires when it reaches 90 seconds of age. Check it when paying", 90),
        (". It lapses 90 seconds after issuance. Check validity at payment", 90),
    ],
)
def test_use_and_expiry_clauses_compose_with_the_same_approval(use, window, expiry):
    source = policy(f"a person must approve the exact new refund individually. {use}{window}")
    assert limits(compile_policy(source)) == (15000, 6000, expiry)
    assert suggest(source)["draft"] == source


def test_a_clearance_for_payment_requires_a_person_and_one_specific_refund():
    decision = "a human must clear this particular refund for payment"
    tail = (
        ". Use their clearance just once. It is invalid if it has reached "
        "three minutes of age when we pay"
    )
    assert limits(compile_policy(policy(decision + tail))) == (15000, 6000, 180)
    for changed in ("a human may clear this refund for payment", "a person must clear the order"):
        with pytest.raises(ValueError):
            compile_policy(policy(changed + tail))


@pytest.mark.parametrize(
    "tail",
    [
        "Honor it once at most. The approval must be under one minute old",
        "Reject it if it is over one minute old. Use the approval once",
        "Use their approval once per agent. It must be under a minute old",
        "Honor their approval once it is less than a minute old",
        "Honor their approval once its age at payout is under a minute",
        "Use their approval once and only when the request's age at payout is under a minute",
        "Use that approval once and only when its age at booking is under a minute",
        "Use that approval once and only when its age at payout is under a minute at settlement",
        "Use that approval once. Reject it if it is less than a minute old at payment",
        "Use their approval once. Reject it if it is over a minute old at boarding",
        "Use that approval once. Check it when paying",
        "The approval is usable once and expires after 50 seconds. Check validity at check-in",
        "The approval is valid once. It expires after 50 seconds. Check the request at payout",
    ],
)
def test_new_followups_do_not_supply_a_missing_grant_age_or_authority(tail):
    source = policy(f"a person must approve this specific request. {tail}")
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source)
