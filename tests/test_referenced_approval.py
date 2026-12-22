"""The refund, its amount and the human grant must retain their distinct roles."""

import pytest

from src.approval_english import approval_seconds, request_clock
from src.policy import compile_policy, evaluate, limits, load_artifact
from src.proposal import suggest


def policy(action):
    return (
        "Total refunds per order must not exceed $681. "
        f"If that total exceeds $123, {action}. "
        "Use only the original payment method."
    )


@pytest.mark.parametrize(
    "action, expiry",
    [
        (
            (
                "a person must have signed off on the refund under consideration and its amount. "
                "The sign-off is single-use and may be up to 74 seconds old when payment is made"
            ),
            75,
        ),
        (
            (
                "get a person's single-use consent for this specific refund being released. "
                "It must be less than a minute and 14 seconds old when the funds are disbursed"
            ),
            74,
        ),
        (
            (
                "a human must authorize the exact refund being paid for the amount requested. "
                "That authorization can be used only once and lapses as soon as it turns "
                "74 seconds old, so check its age at payout"
            ),
            74,
        ),
        (
            (
                "require a human to approve the exact refund requested and its exact amount "
                "for one use. At payout, at most 74 seconds may have elapsed since approval"
            ),
            75,
        ),
        (
            (
                "a person must clear the exact refund at hand. Never reuse the clearance "
                "or pay more than 74 seconds after it was granted"
            ),
            75,
        ),
        (
            (
                "at payment, require one-time permission from a person for this particular refund. "
                "The permission must be under 74 seconds old at that point"
            ),
            74,
        ),
    ],
)
def test_measure_the_grant_when_the_refund_is_paid(action, expiry):
    source = policy(action)
    artifact = load_artifact(compile_policy(source))
    assert limits(artifact) == (68100, 12300, expiry)
    assert artifact["controls"][1]["quote"] == f"If that total exceeds $123, {action}."
    assert suggest(source)["draft"] == source
    for age, failed in ((expiry - 1, []), (expiry, ["REVIEW"])):
        assert evaluate(artifact, projected_cents=12301, original=True, approval_age=age) == failed


@pytest.mark.parametrize(
    "decision",
    [
        "a human must clear this particular refund being processed",
        "a person must have signed off on this exact refund and its amount",
        "the specific refund for the exact amount requested must be authorized by a human",
    ],
)
def test_a_description_of_the_refund_cannot_supply_the_grant_age(decision):
    action = (
        f"{decision}, and it may be up to 45 seconds old at payout and the approval is single-use"
    )
    assert request_clock(action)
    assert approval_seconds(action) is None
    assert approval_seconds(action.replace("it may", "the approval may")) == 46


@pytest.mark.parametrize(
    "action",
    [
        "require single-use human approval for this request. It must be under a minute old at payment",
        "require single-use human approval for this request, and it may be up to a minute old at payout",
        "get one-time human approval for this refund for the amount requested within the last 2 minutes",
        "obtain human approval for the specific refund requested under a minute ago, usable once",
        "require single-use human approval for this exact refund. It must be under a minute old",
        "get a person's one-time consent for this exact refund. It must be under a minute old at booking",
        "a person must clear this refund. Never reuse the clearance or pay a minute after it was granted",
        "a human must clear this refund. Never reuse the clearance or pay more than a minute after filing",
        "require a human to approve this refund for one use. At payment, at least a minute must have elapsed since approval",
        "require a human to approve this refund for one use. At payment, at most a minute may have elapsed since the request",
        "a human may approve this exact refund and its amount. The approval is single-use and expires after a minute",
        "a human must authorize this refund for up to the amount requested. The approval is single-use and expires after a minute",
        "a human must authorize this refund and its amount. The reviewer must be a manager. The approval is single-use and expires after a minute",
        "get single-use human consent for this refund. The consent must be under a minute old at that point",
    ],
)
def test_no_unstated_antecedents_or_extra_conditions(action):
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(policy(action))
