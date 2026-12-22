"""Definition, limit and later references must use the same order and quantity."""

import pytest

from src.policy import compile_policy, limits
from src.proposal import suggest

DECISION = "a human must approve this exact refund"
AGE = "The approval is single-use and must be less than 52 seconds old at payout."
ROUTE = "Use only the original form of payment."
REVIEW = f"When that total comes to at least $42.25, {DECISION}. {AGE}"
DEFINITION = (
    "The running refund total for each booking includes all prior refunds and this request."
)


@pytest.mark.parametrize("link", [" ", "\r\n", "\t", "\n  "])
@pytest.mark.parametrize("noun", ["It", "This amount", "The running total", "That sum"])
@pytest.mark.parametrize("pending", [False, True])
def test_assembled_limit_preserves_source_and_basis(link, noun, pending):
    definition = (
        DEFINITION.replace("refunds and", "refunds, all open refunds and")
        if pending
        else DEFINITION
    )
    cap = definition + link + f"{noun} must stay below USD 126.34."
    source = f"{ROUTE} {cap} {REVIEW}"
    policy = compile_policy(source)
    assert limits(policy) == (12633, 4224, 52)
    assert ("projection" in policy) is pending
    assert policy["controls"][0]["quote"] == cap
    draft = suggest(source)
    assert draft["draft"] == source
    assert draft["evidence"]["cap"]["quote"] == cap


@pytest.mark.parametrize(
    "trigger, free",
    [
        ("When this total comes to at least $30", 2999),
        ("Above $30 on that calculation", 3000),
        ("At a cumulative $30 or more", 2999),
        ("When that total reaches $30 or higher", 2999),
    ],
)
def test_implicit_basis_requires_an_earlier_order_total(trigger, free):
    cap = f"{DEFINITION} Keep that figure at or below $310."
    review = f"{trigger}, {DECISION}. {AGE}"
    assert limits(compile_policy(f"{cap} {review} {ROUTE}")) == (31000, free, 52)
    with pytest.raises(ValueError):
        compile_policy(f"{review} {cap} {ROUTE}")


@pytest.mark.parametrize(
    "edit",
    [
        ("all prior refunds", "all other purchases"),
        ("prior refunds", "prior refunds from last week"),
        ("each booking", "each passenger"),
        ("includes", "usually includes"),
        ("includes", "excludes"),
        ("includes", "may include"),
        ("this request", "this request and taxes"),
        ("It must", "The fare must"),
        ("It must", "It generally must"),
        ("below $240", "below $240 unless approved"),
        ("at least $42.25", "at least $42.25 before this payment"),
    ],
)
def test_unpreserved_terms_cannot_be_hidden_by_reference_resolution(edit):
    source = f"{DEFINITION} It must stay below $240. {REVIEW} {ROUTE}"
    assert edit[0] in source
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source.replace(*edit))
