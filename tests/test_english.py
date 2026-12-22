"""Check sentence boundaries, quantities and the authority granted by English refund rules."""

from contextlib import closing

import pytest

from src.demo import audit, request
from src.gateway import Gateway
from src.policy import compile_policy, limits, load_artifact
from src.proposal import accept, suggest

CAP = "Limit the sum of all refunds on each order to five hundred dollars."
REVIEW = (
    "If a refund would bring the order's cumulative refunds above $100, a human must have "
    "approved that specific refund for a single use within the preceding five minutes."
)
ROUTE = "Send every refund exclusively to the payment method used for the original purchase."
PARAGRAPH = f"{CAP} {REVIEW} {ROUTE}"


def test_equivalent_limit_and_trailing_only():
    policy = compile_policy(
        f"Total refunds per order cannot be more than $500. {REVIEW} "
        "Refunds must go to the original payment method only."
    )
    assert limits(policy) == (50000, 10000, 300)


@pytest.mark.parametrize(("trigger", "automatic"), [("above", 10000), ("to at least", 9999)])
def test_paragraph_preserves_quotes_and_enforces_equality_across_desks(trigger, automatic):
    review = REVIEW.replace("above", trigger)
    source = f"{CAP} {review} {ROUTE}"
    policy = load_artifact(compile_policy(source))
    assert policy["source"] == source
    assert [(c["line"], c["quote"]) for c in policy["controls"]] == [
        (1, CAP),
        (1, review),
        (1, ROUTE),
    ]
    assert limits(policy) == (50000, automatic, 300)
    with closing(Gateway(policy, clock=lambda: 0)) as ledger:
        ledger.call("west", request("first", 6000))
        at = ledger.call("east", request("next", 4000))
        assert at["failed"] == ([] if trigger == "above" else ["REVIEW"])
        bundle = ledger.export()
    assert [p["amount_cents"] for p in bundle["payments"]] == (
        [6000, 4000] if trigger == "above" else [6000]
    )
    assert audit(bundle) == bundle["head"]


@pytest.mark.parametrize("trigger", ["reaches 12.5 dollars", "goes over 12.49 dollars"])
def test_reversed_condition_and_decimal_amounts_share_one_reviewable_cent(trigger):
    route = "* Return each refund to the original form of payment."
    review = (
        "- Obtain one-time human approval for this particular refund within the past half hour "
        f"whenever the running refund total for an order {trigger}"
    )
    cap = "Keep the combined refunds on each order below USD 12.51."
    policy = compile_policy(f"{route}\r\n\r\n{review}; {cap}")
    assert limits(policy) == (1250, 1249, 1800)
    assert [(c["line"], c["quote"]) for c in policy["controls"]] == [
        (3, cap),
        (3, review),
        (1, route),
    ]


@pytest.mark.parametrize(
    ("money", "period", "cents", "seconds"),
    [
        ("one dollar", "one second", 100, 1),
        ("nineteen dollars", "twenty-four hours", 1900, 86400),
        ("two hundred and thirty-seven dollars", "one hundred twenty seconds", 23700, 120),
        ("USD 99.01", "half an hour", 9901, 1800),
    ],
)
def test_quantities_in_context(money, period, cents, seconds):
    text = PARAGRAPH.replace("$100", money).replace("five minutes", period)
    assert limits(compile_policy(text)) == (50000, cents, seconds)


@pytest.mark.parametrize(
    ("words", "replacement"),
    [
        ("all refunds on each order", "all refunds per customer"),
        ("each order", "a order"),
        ("the order's cumulative refunds", "this desk's cumulative refunds"),
        ("would bring", "would takes"),
        ("above $100", "to about $100"),
        ("a human must", "a human or an agent must"),
        ("that specific refund", "the order"),
        (" for a single use", ""),
        ("preceding five minutes", "next five minutes"),
        ("five minutes", "twenty-five hours"),
        ("five minutes", "five to ten minutes"),
        ("five minutes", "one minutes"),
        ("five minutes", "a hour"),
        ("five hundred dollars", "five hundred hundred dollars"),
        ("five hundred dollars", "five hundred dollar"),
        ("$100", "one hundred and twenty-ten dollars"),
        ("$100", "USD 99.001"),
        ("every refund", "every domestic refund"),
        ("the original purchase", "the most recent purchase"),
        (ROUTE, ROUTE + " Exceptions apply to cash bookings."),
        (ROUTE, ROUTE + " Return all refunds to the original payment method."),
    ],
)
def test_unsupported_change_rejects_whole_paragraph(words, replacement):
    with pytest.raises(ValueError, match="line 1"):
        compile_policy(PARAGRAPH.replace(words, replacement))


@pytest.mark.parametrize(
    ("condition", "automatic"),
    [
        ("the refund total per order is $30 or more", 2999),
        ("the total refunded on this order, including this refund, is above $30", 3000),
        ("the order’s combined refunds reach or exceed thirty dollars", 2999),
        ("this refund brings the order's refund total to $30 or higher", 2999),
        ("previous refunds for this order plus this refund exceed thirty dollars", 3000),
    ],
)
def test_equality_with_compound_subjects_and_reversed_obligation(condition, automatic):
    action = "obtain a human's one-time approval for this refund less than ten minutes ago"
    for sentence in (f"When {condition}, {action}", f"{action} when {condition}"):
        text = f"{ROUTE} {CAP} {sentence}."
        assert limits(compile_policy(text)) == (50000, automatic, 600)
        assert suggest(text)["draft"] == text


@pytest.mark.parametrize(
    "condition",
    [
        "At a projected refund amount of $30 or more on this order",
        "If earlier refunds on this order plus a pending payment exceed $30",
        "If any payment plus earlier refunds for this order exceed $30",
        "If previous refunds for another order plus this refund exceed $30",
        "If the order's cumulative refunds excluding this one are above $30",
        "If this refund would bring the total refunds on that order above $30 or more",
    ],
)
def test_an_unrelated_payment_or_incomplete_sum_cannot_create_a_trigger(condition):
    action = "require single-use human approval for this refund within the last ten minutes."
    with pytest.raises(ValueError):
        compile_policy(f"{CAP} {condition}, {action} {ROUTE}")


def test_soft_wraps_preserve_verbatim_source_through_review_and_ledger(tmp_path):
    review = (
        "If this order’s cumulative refunds are fifty‑five cents or more,\r\n"
        "obtain a human’s one‑time approval for this refund less than a minute ago."
    )
    cap = "Total refunds per order must stay below one hundred and two dollars and one cent."
    text = f"{ROUTE}\r\n{review}\r\n{cap}"
    artifact = load_artifact(compile_policy(text))
    assert limits(artifact) == (10200, 54, 60)
    assert [(c["line"], c["quote"]) for c in artifact["controls"]] == [
        (4, cap),
        (2, review),
        (1, ROUTE),
    ]
    original = text.replace(ROUTE, "We send every refund to the original payment method only.")
    proposal = suggest(original)
    assert review in proposal["draft"] and cap in proposal["draft"]
    out = tmp_path / "reviewed.txt"
    accept(proposal, proposal["digest"], out)
    assert out.read_bytes() == proposal["draft"].encode()
    with closing(Gateway(artifact, clock=lambda: 0)) as gateway:
        gateway.call("west", request("first", 54))
        assert gateway.call("east", request("next", 1))["failed"] == ["REVIEW"]
        bundle = gateway.export()
        assert audit(bundle) == bundle["head"]


@pytest.mark.parametrize(
    "money",
    [
        "two cents and three cents",
        "one dollars and a cent",
        "4.12 dollars and one cent",
        "two dollars and 100 cents",
        "0.1 cents",
        "one cents",
        "99 cent",
        "1 dollar and 01 cent",
    ],
)
def test_ambiguous_cents_are_rejected(money):
    with pytest.raises(ValueError):
        compile_policy(PARAGRAPH.replace("$100", money))
