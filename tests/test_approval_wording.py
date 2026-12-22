"""Keep the payment clock, one use and scope on the same human decision."""

import pytest

from src.policy import compile_policy, evaluate, limits, load_artifact


def policy(action):
    return (
        "Total refunds per order must not exceed $200. "
        f"If that total exceeds $45, {action}. "
        "Refund only to the original payment method."
    )


@pytest.mark.parametrize(
    "action, expiry",
    [
        (
            (
                "a person must approve the refund itself. Use that approval once only. "
                "It must still be under 47 seconds old at payment"
            ),
            47,
        ),
        (
            (
                "a human must sign off on this exact refund. A sign-off can only be used once "
                "and can be at most 46 seconds old when the funds leave us"
            ),
            47,
        ),
        (
            (
                "require human authorization for this refund. The authorization is single-use "
                "and expires 47 seconds after it is given. Verify it is still valid when paying out"
            ),
            47,
        ),
        (
            (
                "this refund needs its own one-use human sign-off. We accept sign-offs up to "
                "and including 46 seconds old at payout"
            ),
            47,
        ),
        (
            (
                "require mandatory human approval for this refund. At payout, accept a single-use "
                "approval no more than 46 seconds old"
            ),
            47,
        ),
        (
            (
                "get a human to approve this exact refund. Never reuse an approval. At payment "
                "it can be no older than a minute, including exactly 60 seconds"
            ),
            61,
        ),
    ],
)
def test_enforce_the_first_expired_second(action, expiry):
    artifact = load_artifact(compile_policy(policy(action)))
    assert limits(artifact) == (20000, 4500, expiry)
    assert artifact["controls"][1]["quote"] == f"If that total exceeds $45, {action}."
    for age, failed in ((expiry - 1, []), (expiry, ["REVIEW"])):
        assert evaluate(artifact, projected_cents=4501, original=True, approval_age=age) == failed


@pytest.mark.parametrize(
    "tail",
    [
        "A sign-off can be used once per desk and must still be under a minute old",
        "At payout, accept a single-use approval under 60 seconds old at settlement",
        "At payment, accept a single-use approval under 60 seconds old unless renewed",
        "We accept approvals up to and including one minute old at payout",
        "The approval is single-use. Check that it is still valid at payout",
        "The approval is single-use and expires after a minute. Verify it is valid at booking",
        "Never reuse an approval. It must be under one minute old, including exactly one minute",
        "Use the approval once. It can be at most a minute old, including exactly 61 seconds",
        "Use the approval once. It can be at most a minute old, including exactly 60 seconds twice",
    ],
)
def test_no_omissions_exceptions_or_conflicting_times(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a person must sign off on this request. {tail}"))


@pytest.mark.parametrize("verb", ["must still be under", "can be at most"])
def test_a_request_does_not_supply_the_approval_age(verb):
    action = f"require single-use human approval for this request, and it {verb} a minute old"
    with pytest.raises(ValueError):
        compile_policy(policy(action))
