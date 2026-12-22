"""A payment prohibition must measure the age of the same single-use grant."""

import pytest

from src.policy import compile_policy, evaluate, limits


def policy(action):
    return (
        "Total refunds per order must not exceed $500. "
        f"If that total exceeds $70, {action}. "
        "Use only the original payment method."
    )


@pytest.mark.parametrize(
    "use",
    [
        "Only one payment can be made against that approval",
        "No approval may be used more than once",
        "The approval may be used only once",
    ],
)
@pytest.mark.parametrize(
    "age, expiry",
    [
        ("Do not pay if the approval is 5 minutes old or older at payout", 300),
        ("Never pay out if the approval is older than five minutes", 301),
        ("Reject it at payment if its age exceeds 4 hours", 14401),
        ("Reject it when we pay if its age is at least four hours", 14400),
        ("Its age at payout must not exceed 600 seconds", 601),
    ],
)
def test_payment_prohibitions_preserve_the_first_expired_second(use, age, expiry):
    source = policy(f"a human must approve this exact request. {use}. {age}")
    artifact = compile_policy(source)
    assert limits(artifact) == (50000, 7000, expiry)
    for seconds, failed in ((expiry - 1, []), (expiry, ["REVIEW"])):
        actual = evaluate(artifact, projected_cents=7001, original=True, approval_age=seconds)
        assert actual == failed


def test_named_authorization_can_carry_the_use_limit_in_the_requirement():
    action = (
        "obtain a human's one-time authorization tied to this exact request. "
        "Do not pay if the authorization is 5 minutes old or older at payout"
    )
    assert limits(compile_policy(policy(action))) == (50000, 7000, 300)


def test_a_request_can_have_its_own_age_even_at_payment():
    action = (
        "require single-use human approval for this request. "
        "Reject it at payment if its age exceeds an hour"
    )
    with pytest.raises(ValueError):
        compile_policy(policy(action))
    named = action.replace("Reject it", "Reject that approval")
    assert limits(compile_policy(policy(named))) == (50000, 7000, 3601)


def test_reiterating_the_same_request_preserves_the_binding():
    action = (
        "a human must authorize this request and this request alone. "
        "No authorization can be used more than once. "
        "When the refund is paid, fewer than 25 minutes must have passed since authorization"
    )
    assert limits(compile_policy(policy(action))) == (50000, 7000, 1500)
    with pytest.raises(ValueError):
        compile_policy(policy(action.replace("and this request", "and that request")))


@pytest.mark.parametrize(
    "tail",
    [
        "Reject it at payment if its age exceeds 4 hours. The approval is single-use",
        "No approval can be used twice. Do not pay if it is older than 4 hours",
        "No approval can be reused. Do not pay if the request is older than 4 hours",
        "No approval can be reused. Reject it at boarding if its age exceeds 4 hours",
        "No approval can be reused. Reject it at payout if its age exceeds 4 hours at payment",
        "Do not pay if the approval is older than 4 hours and single-use",
        "No approval can be reused. The request's age at payout must not exceed 4 hours",
    ],
)
def test_missing_antecedents_and_qualified_expiries_fail(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a human must approve this exact request. {tail}"))


@pytest.mark.parametrize(
    "use",
    [
        "Only one payment per agent can be made against that approval",
        "Only one payment can be made against that approval per day",
        "No approval can be used twice unless a supervisor agrees",
        "Only one payment can be made against that approval. Never reuse it",
    ],
)
def test_qualified_or_repeated_use_limits_fail(use):
    action = f"a human must approve this request. {use}. Approval expires after four hours"
    with pytest.raises(ValueError):
        compile_policy(policy(action))
