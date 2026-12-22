"""A monetary label alone cannot prove which refunds enter the total."""

from itertools import permutations

import pytest

from src.policy import compile_policy, limits
from src.proposal import clarify, suggest, verify_proposal
from src.verify import verify

CAP = "Total refunds per order must not exceed $201.75"
ALL = CAP + ", including all paid refunds, all pending refunds and this request."
REVIEW = "If total refunds on an order exceed $51, require one-time human approval for this exact refund within the last 70 seconds."
ROUTE = "Refund only to the original payment method."
PROJECTION = "paid_pending_and_proposed"


@pytest.mark.parametrize(
    "cap",
    [
        ALL,
        "Keep the sum of paid, pending, and newly requested refunds for each booking below $201.76.",
        "For one order, the sum of completed refunds, outstanding refunds and this request must stay at or below $201.75.",
        "Never let refunds for a given order reach $201.76, counting prior refunds, any still in progress and the current refund.",
        "Limit combined refunds on this order to $201.75, including this refund and all earlier ones, paid or pending.",
        "The running total on this booking includes every refund already paid or pending plus this request and must be under $201.76.",
    ],
)
def test_independent_of_sentence_order(cap):
    for sequence in permutations((cap, REVIEW, ROUTE)):
        source = "\n".join(sequence)
        artifact = compile_policy(source)
        assert artifact["projection"] == PROJECTION
        assert limits(artifact) == (20175, 5100, 70)
        assert artifact["controls"][0]["quote"] == cap
        draft = suggest(source)
        assert draft["draft"] == source
        assert draft["check"]["projection"] == draft["evidence"]["cap"]["projection"] == PROJECTION
        assert verify_proposal(draft, draft["digest"]) == draft


@pytest.mark.parametrize(
    "tail",
    [
        "excluding other pending refunds",
        "including only some pending refunds and this request",
        "including open refunds on other orders and this request",
        "including all paid refunds, disputed refunds and this request",
        "counting this request alongside every pending refund",
        "including every paid refund and one pending refund",
        "including previous refunds, any still in progress and the pending refund",
        "including all paid refunds, all pending refunds and this request after departure",
    ],
)
def test_unclear_components_cannot_be_guessed_or_deleted(tail):
    source = f"{CAP}, {tail}. {REVIEW} {ROUTE}"
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(source)
    for answer in (CAP + ".", ALL):
        with pytest.raises(ValueError):
            clarify(source, {"1": answer})


def test_a_separate_paid_only_formula_cannot_inherit_the_cap():
    review = REVIEW.replace("total refunds", "the sum of this refund and prior refunds")
    assert "projection" not in compile_policy(f"{CAP}. {review} {ROUTE}")
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(f"{ALL} {review} {ROUTE}")


def test_projection_evidence_has_its_own_history_even_at_the_cent_boundary():
    for cap, auto in (("201.75", "51"), ("0.02", "0.01"), ("999999.99", "999999.98")):
        policy = compile_policy(
            f"{ALL.replace('201.75', cap)} {REVIEW.replace('$51', '$' + auto)} {ROUTE}"
        )
        result = verify(policy, include_ledgers=True)
        assert result["limits"]["projection"] == PROJECTION
        assert len(result["ledgers"]) == 6
        held, rival, _, sent = result["ledgers"]["pending"]["events"]
        assert rival["pending_cents"] == held["amount_cents"]
        assert rival["after_cents"] == 0
        assert sent["after_cents"] == held["amount_cents"]
