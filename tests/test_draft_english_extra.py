"""Draft paraphrases must preserve the comparison, exact source and all conditions."""

import pytest

from src.policy import compile_policy, limits
from src.proposal import suggest, verify_proposal

CAP = "Total refunds per booking must be below $512."
REVIEW = (
    "At a combined refund amount of $71.25 or more, a person must approve this exact refund. "
    "The approval can be used only once and must be under 82 seconds old at payout."
)
ROUTE = "Pay only by crediting the original payment method."


def reviewed(cap=CAP, review=REVIEW, route=ROUTE):
    source = f"{cap}\r\n{review}\r\n{route}"
    with pytest.raises(ValueError):
        compile_policy(source)
    result = suggest(source)
    assert result["status"] == "requires_operator_review"
    assert verify_proposal(result, result["digest"]) == result
    for key, quote in zip(("cap", "review", "route"), (cap, review, route), strict=True):
        assert result["evidence"][key]["quote"] == quote
    return result


@pytest.mark.parametrize(
    "cap, maximum",
    [
        (CAP + "\r\nInclude the refund you're about to issue.", 51199),
        (CAP + " Count all past refunds and the current one.", 51199),
        ("Cap the combined value of this and earlier refunds for the booking at $512.", 51200),
        (
            (
                "For each booking, we can refund up to $512 in total, "
                "counting the current refund and each previous one."
            ),
            51200,
        ),
        (
            "With this refund added in, the sum of all refunds per booking can be $512 at most.",
            51200,
        ),
    ],
)
def test_inclusions_preserve_equality_and_source(cap, maximum):
    result = reviewed(cap)
    assert result["evidence"]["cap"]["inferred"]
    assert limits(compile_policy(result["draft"])) == (maximum, 7124, 82)


@pytest.mark.parametrize("price", ["US$1,812.25", "1,812.25 US dollars", "1,812.25 USD"])
def test_grouped_price_always_warns(price):
    cap = f"The most we can refund on a booking is {price} in all."
    result = reviewed(cap)
    assert "$1812.25" in result["evidence"]["cap"]["warning"]
    assert limits(compile_policy(result["draft"])) == (181225, 7124, 82)


@pytest.mark.parametrize(
    "trigger, free",
    [
        ("if all refunds on the order, including this refund, total $71.25 or more", 7124),
        ("when this and all prior refunds for the order amount to over $71.25", 7125),
    ],
)
def test_trigger_after_the_approval(trigger, free):
    review = f"A human must approve this particular refund {trigger}. " + REVIEW.split(". ")[1]
    result = reviewed(review=review)
    assert result["evidence"]["review"]["inferred"]
    assert limits(compile_policy(result["draft"])) == (51199, free, 82)


def test_then_needs_a_payout_anchor():
    review = (
        "At payout, if the booking's refund total with this refund included is above $71.25, "
        "we need a human's approval for this refund alone. "
        "The approval must be under 82 seconds old then and cannot be reused."
    )
    assert limits(compile_policy(reviewed(review=review)["draft"])) == (51199, 7125, 82)
    for event in ("At scheduling", "At submission", "At payout if requested"):
        with pytest.raises(ValueError):
            suggest(f"{CAP} {review.replace('At payout', event)} {ROUTE}")


@pytest.mark.parametrize(
    "extra",
    [
        " if the buyer agrees",
        " except on Sundays",
        " unless the customer asks",
        " for online bookings",
        " or give store credit",
    ],
)
def test_conditions_survive_local_paraphrases(extra):
    parts = [CAP + " Include the current refund.", REVIEW, ROUTE]
    for index, sentence in enumerate(parts):
        with pytest.raises(ValueError):
            suggest("\n".join(parts[:index] + [sentence[:-1] + extra + "."] + parts[index + 1 :]))


@pytest.mark.parametrize(
    "bad",
    [
        CAP + " Include only the current refund.",
        CAP + " Include the new refund and the most recent previous refund.",
        CAP + " Include all earlier refunds made today and the new one.",
        "The most we can refund on the booking is 1,20 US dollars in all.",
        "The most we can refund on the booking is US$1,234,500 in all.",
        "The most we can refund on the booking is US$1,500 plus $25 in all.",
        "Cap the combined value of this and earlier refunds for each passenger at $512.",
    ],
)
def test_unrecognized_scope_or_price_is_not_a_total(bad):
    with pytest.raises(ValueError):
        suggest(f"{bad}\n{REVIEW}\n{ROUTE}")
