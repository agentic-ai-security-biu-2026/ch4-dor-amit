"""Approval age and monetary equality are independent in the exact compiler."""

import pytest

from src.policy import compile_policy, evaluate, limits, load_artifact


def policy(window):
    return compile_policy(
        "Total refunds per order must not exceed $400.\n"
        "If total refunds for an order would be at least $70, require single-use human "
        f"approval for this exact refund {window}.\n"
        "Return each refund to the original payment method."
    )


@pytest.mark.parametrize(
    ("window", "expiry"),
    [
        ("within the last seven minutes and thirty seconds", 450),
        ("given in the past one hundred and two minutes and a second", 6121),
        ("less than five minutes old", 300),
        ("no more than five minutes old", 301),
        ("issued less than five minutes before payment", 300),
        ("granted no more than an hour and 3 minutes before payment", 3781),
        ("at most 1439 minutes and 59 seconds old", 86400),
        ("issued within the preceding 24 hours", 86400),
    ],
)
def test_first_expired_second(window, expiry):
    artifact = load_artifact(policy(window))
    assert limits(artifact) == (40000, 6999, expiry)
    for age, failed in [(expiry - 1, []), (expiry, ["REVIEW"]), (-1, ["REVIEW"])]:
        assert evaluate(artifact, projected_cents=7000, original=True, approval_age=age) == failed


@pytest.mark.parametrize(
    "window",
    [
        "no more than 24 hours old",
        "within the last 24 hours and a second",
        "within the last an hour and half an hour",
        "within the last 3 seconds and a minute",
        "within the last 2 minutes and 60 seconds",
        "within the last 7 minutes and 1 seconds",
        "within the last 7 minutes and zero seconds",
        "within the last 5 minutes old",
        "issued less than five minutes old",
        "issued less than five minutes after payment",
        "issued at least five minutes before payment",
        "less than five minutes",
        "more than five minutes old",
    ],
)
def test_unclear_or_out_of_range_age_rejects_document(window):
    with pytest.raises(ValueError, match="line 2"):
        policy(window)
