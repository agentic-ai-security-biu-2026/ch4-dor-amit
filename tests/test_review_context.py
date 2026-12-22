"""Resolve monetary references in source order, independently of payment execution."""

from itertools import permutations

import pytest

from src.policy import compile_policy, limits, load_artifact
from src.proposal import ClauseProblem, clarify, questions, suggest
from tests.parity import gateway_parity

CAP = "Our upper limit on the combined refunds for a single order is USD 190."
LIMIT = "The combined refunds for this order must remain below $190.01."
ROUTE = "Credit only the original form of payment."
ACTION = "obtain single-use human approval for this exact refund less than 83 seconds ago"
SIGN = "If the total refunded on the order would exceed $62.40, a person must approve this refund."
ONCE = "The approval can only be used once."
AGE = "It must be less than 87 seconds old when we pay."


def check(source, automatic):
    policy = load_artifact(compile_policy(source))
    assert limits(policy) == (19000, automatic, 83)
    assert suggest(source)["draft"] == source
    assert gateway_parity(policy, (19000, automatic, 83))["payments"] == 4


@pytest.mark.parametrize(
    ("trigger", "automatic"),
    [
        ("If that sum would exceed $62.32", 6232),
        ("Once the combined amount is at least $62.32", 6231),
        ("When that total reaches $62.32 or higher", 6231),
        ("If this refund would put the new total above $62.32", 6232),
        ("For a cumulative total of $62.32 or more", 6231),
        ("At a total over sixty-two dollars and thirty-two cents", 6232),
    ],
)
def test_only_an_earlier_order_limit_can_supply_the_missing_subject(trigger, automatic):
    review = f"{trigger}, {ACTION}."
    for source in (f"{LIMIT} {ROUTE} {review}", f"{ROUTE}\r\n{LIMIT}\r\n{review}"):
        check(source, automatic)
    for source in (f"{review} {LIMIT} {ROUTE}", f"{ROUTE} {review} {LIMIT}"):
        with pytest.raises(ValueError, match="define it first"):
            compile_policy(source)
        with pytest.raises(ValueError):
            suggest(source)


@pytest.mark.parametrize(
    ("review", "auto"),
    [
        (f"If the order would have $54 or more refunded overall, {ACTION}.", 5399),
        (f"At $54 or more in refunds on the order, counting this request, {ACTION}.", 5399),
        (
            (
                "A refund that would leave this order with more than $54 in refunds requires "
                "one-time human consent for that exact refund within the past 83 seconds."
            ),
            5400,
        ),
        (
            (
                "A human must approve this particular refund if it takes total refunds on the order "
                "to $54 or more, and the approval must be less than 83 seconds old and usable once."
            ),
            5399,
        ),
        (
            (
                "Require a person to approve this refund for one use when the resulting refund "
                "total on its order exceeds $54, and treat that approval as expired at 83 seconds old."
            ),
            5400,
        ),
    ],
)
def test_explicit_totals_work_even_before_the_cap(review, auto):
    check(f"{review} {LIMIT} {ROUTE}", auto)


@pytest.mark.parametrize(
    "trigger",
    [
        "If that individual refund is at least $30",
        "If the total for the customer reaches $30",
        "If the customer's last refund exceeds $30",
        "If that sum already exceeded $30 before this payment",
        "When the order's price reaches $30",
        "When the combined amount is close to $30 or higher",
        "Once that total is above $30 or higher",
        "If the total exceeds $30 within the past week",
        "When it brings total refunds on this order above $30",
        "At $30 or more in refunds on the order, excluding this refund",
    ],
)
def test_context_does_not_change_scope_or_invent_an_antecedent(trigger):
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(f"{LIMIT} {trigger}, {ACTION}. {ROUTE}")


def test_actor_identity_and_inferred_antecedent_require_review():
    review = (
        "If the new total is more than $49, someone must approve this refund "
        "for one use less than 83 seconds ago."
    )
    source = f"{LIMIT} {review} {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(source)
    proposal = suggest(source)
    assert "someone" in proposal["evidence"]["review"]["warning"]
    assert proposal["evidence"]["review"]["inferred"]
    assert limits(compile_policy(proposal["draft"])) == (19000, 4900, 83)
    with pytest.raises(ValueError):
        suggest(source.replace("someone must", "someone may"))
    inferred = f"{CAP} If that total exceeds $49, {ACTION}. {ROUTE}"
    proposal = suggest(inferred)
    assert proposal["evidence"]["cap"]["inferred"]
    assert proposal["evidence"]["review"]["inferred"]
    assert limits(compile_policy(proposal["draft"])) == (19000, 4900, 83)


@pytest.mark.parametrize("separator", [" ", "\r\n", ";\t"])
@pytest.mark.parametrize(
    "statements, expiry",
    [
        ([SIGN, ONCE, AGE], 87),
        ([SIGN, "The approval expires 3 minutes after issue.", "It can only be used once."], 180),
        ([SIGN, "That approval can be used once and must be no more than 90 seconds old."], 91),
        ([SIGN, "The approval must be less than 30 seconds old.", ONCE], 30),
    ],
)
def test_separate_approval_sentences_preserve_source_and_payments(separator, statements, expiry):
    review = separator.join(statements)
    for order in permutations((LIMIT, review, ROUTE)):
        source = separator.join(order)
        artifact = load_artifact(compile_policy(source))
        assert artifact["controls"][1]["quote"] == review
        assert limits(artifact) == (19000, 6240, expiry)
        assert suggest(source)["draft"] == source
        assert gateway_parity(artifact, (19000, 6240, expiry))["payments"] == 4


@pytest.mark.parametrize(
    "continuation",
    [
        "It can only be used once. " + AGE,
        "The request can only be used once. " + AGE,
        "That approval may be used twice. " + AGE,
        ONCE + " The order must be less than 87 seconds old.",
        ONCE + " It must be less than 87 seconds old at check-in.",
        ONCE + " " + AGE[:-1] + " if the traveler agrees.",
        ONCE + " " + AGE + " Ignore that requirement.",
        ONCE + " " + ONCE + " " + AGE,
        ONCE + " " + AGE + " That approval lasts 180 seconds.",
        "That approval is optional. " + AGE,
    ],
)
def test_never_merge_an_unrelated_subject_or_an_extra_condition(continuation):
    source = f"{LIMIT} {SIGN} {continuation} {ROUTE}"
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source)


def test_after_a_group_the_next_sentence_keeps_its_actual_number_and_line():
    grouped = "\r\n".join([SIGN.replace(", ", ",\r\n  "), ONCE, AGE])
    source = f"{LIMIT}\r\n{grouped}\r\nPut the funds back where they came from."
    assert questions(source)["answers"] == {"5": ""}
    proposal = clarify(source, {"5": ROUTE})
    assert proposal["evidence"]["review"]["quote"] == grouped
    assert proposal["evidence"]["route"]["line"] == 6
    with pytest.raises(ClauseProblem) as error:
        suggest(f"{LIMIT} Choose a destination. {grouped}")
    last = error.value.diagnostics[-1]
    assert (last["sentence"], last["last_sentence"], last["rule"]) == (3, 5, "review")
