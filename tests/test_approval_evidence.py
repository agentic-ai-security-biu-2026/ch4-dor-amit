"""Payment-time checks must measure the approval that the payout consumes."""

import pytest

from src.approval_english import approval_seconds
from src.policy import compile_policy, evaluate, limits, load_artifact
from src.proposal import suggest


def policy(action):
    return (
        "Keep total refunds per order below $211.01. "
        f"If total refunds on the order exceed $67, {action}. "
        "Use only the original payment method."
    )


@pytest.mark.parametrize(
    "use",
    [
        "Consume the approval upon first use",
        "Their authorization covers a single payout",
        "The approval must be consumed when used",
        "That approval is good for one payment only",
    ],
)
@pytest.mark.parametrize(
    "test, expiry",
    [
        ("When issuing the refund, reject any approval aged a minute and 17 seconds or more", 77),
        ("Reject it if it is older than 77 seconds when we release payment", 78),
        ("Accept it only if fewer than 77 seconds have passed since it was granted at payout", 77),
        ("Verify that the approval is at most 77 seconds old when the payout is made", 78),
    ],
)
def test_use_and_age_retain_source_and_expire_at_the_right_second(use, test, expiry):
    action = f"a person must authorize this refund specifically. {use}. {test}"
    source = policy(action)
    artifact = load_artifact(compile_policy(source))
    assert limits(artifact) == (21100, 6700, expiry)
    assert (
        artifact["controls"][1]["quote"] == f"If total refunds on the order exceed $67, {action}."
    )
    assert suggest(source)["draft"] == source
    for age, expected in ((expiry - 1, []), (expiry, ["REVIEW"])):
        assert evaluate(artifact, projected_cents=6701, original=True, approval_age=age) == expected


@pytest.mark.parametrize(
    "action, expiry",
    [
        (
            (
                "a human must sign off on that request. Use the sign-off just once, and only if "
                "no more than an hour and 7 minutes have elapsed since it was given at payment"
            ),
            4021,
        ),
        (
            (
                "obtain human approval bound exclusively to this request. It is valid for a single "
                "use and must be less than 71 seconds old when we issue the payment"
            ),
            71,
        ),
        (
            (
                "obtain a person's one-time permission for this refund. Check its age when issuing "
                "payment. Accept it only if it is under two minutes old"
            ),
            120,
        ),
        (
            (
                "a human must approve this exact refund for one use. Verify the approval's age "
                "when the funds are paid out and reject it if it is more than two minutes old"
            ),
            121,
        ),
    ],
)
def test_explicit_grant_can_support_an_immediate_check(action, expiry):
    assert limits(compile_policy(policy(action))) == (21100, 6700, expiry)


@pytest.mark.parametrize(
    "action",
    [
        "a human must approve this request. It covers one payout. The approval expires after a minute",
        "a person must approve this request for one use and check that less than one minute has passed since issuance",
        "obtain one-time human approval for this request and only if less than one minute has elapsed since it was issued",
        "require a person's single-use approval for this request specifically and verify that it is under 45 seconds old",
        "get single-use human approval for this request, fewer than 45 seconds old when paid",
        "a person must authorize this request. Consume it on use. The approval expires after a minute",
        "a person must authorize this request for one use. Check its age at payment and accept it only if it is under a minute old",
        "get single-use human approval tied solely to this request. It must be under 52 seconds old at payout",
        "get a person's one-time approval for this request. Check its age at booking and accept it only if it is under 52 seconds old",
        "obtain human approval bound to this order. The approval covers one payout and expires after a minute",
        "get human approval. That approval covers one payout only. Reject it if it is over a minute old",
        "obtain human approval for this refund. It is valid for one use per agent and expires after a minute",
        "a person must approve this refund. Their approval covers one payout unless renewed and expires after a minute",
        "a human must approve this refund. Consume the approval on use. Reject any request aged a minute or more",
        "a person must authorize this refund for one use. At payout reject any authorization aged 77 seconds or less",
        "a person must sign off on this refund. Use the sign-off once and only if less than a minute has elapsed since the order was placed",
    ],
)
def test_no_inference_from_a_request_or_an_unrelated_clock(action):
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(policy(action))


@pytest.mark.parametrize(
    "age",
    [
        "at payout reject the approval if it is over 70 seconds old when we pay",
        "check its age at payment and accept it only if it is under 70 seconds old at settlement",
        "reject any approval aged a minute or more unless the passenger agrees",
        "reject the request if it is over 70 seconds old",
        "only if fewer than two minutes have passed since the request was made",
        "only if at least two minutes have elapsed since it was issued",
        "only if fewer than two minutes have elapsed since it was issued at boarding",
        "verify that the approval is under 70 seconds old when issuing it",
    ],
)
def test_one_comparison_against_a_single_payment_event(age):
    assert (
        approval_seconds(f"require human approval for this refund, use it once and {age}") is None
    )
