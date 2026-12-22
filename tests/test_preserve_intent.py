"""Changing the subject or adding a condition cannot silently produce the same draft."""

from itertools import product

import pytest

from src.policy import compile_policy, limits
from src.proposal import build, clarify, suggest

CAP = "Total refunds per order must not exceed $150."
CONDITION = "If the total refunds on an order exceed $60, "
REVIEW = CONDITION + "require single-use human approval for that refund less than ten minutes old."
ROUTE = "Refund only to the original payment method."
POLICY = (CAP, REVIEW, ROUTE)


def reject(rule, new):
    source = " ".join(new if clause == rule else clause for clause in POLICY)
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(source)
    # A second reader cannot simply re-submit a well-formed but incomplete
    # version. Try both kinds of equality to distinguish a quantity violation
    # from the omitted obligation.
    for cap, review in product(("inclusive", "exclusive"), ("above", "at_least")):
        with pytest.raises(ValueError):
            build(source, {"cap": cap, "review": review, "route": "original"})
    with pytest.raises(ValueError):
        clarify(source, {str(POLICY.index(rule) + 1): rule})


@pytest.mark.parametrize(
    "sentence",
    [
        "Total refunds per order below $150 are not permitted.",
        "A receipt is required for total refunds per order below $150.",
        "Total refunds per order below $150 are prohibited.",
        "Total refunds per order below $150.",
        "Document total refunds per order up to $150.",
        "The maximum commission on total refunds per order is $150.",
        "Total refunds per order must not exceed $150, less any applicable fees.",
        "Total refunds per order must not exceed $150 CAD.",
        "Total refunds per order must not exceed $150, not inclusive.",
        "Total refunds per order are no longer capped at $150.",
        "Total refunds per order were formerly capped at $150.",
        "Total refunds per order are optionally capped at $150.",
        "Total refunds per order are capped at no less than $150.",
    ],
)
def test_reporting_thresholds_and_altered_amounts_do_not_impose_a_cap(sentence):
    reject(CAP, sentence)


@pytest.mark.parametrize(
    "subject",
    [
        "the total of refunds on each leg of a booking",
        "the total of refunds for each ticket of an order",
        "the total refund for each seat of an order",
        "the total refunded to each passenger on an order",
        "the total of refunds on a cancelled booking",
        "the total of refunds on a business order",
        "the total of refunds on the order today",
        "the total of refunds on the order since midnight",
        "the total of refunds on an order so far",
        "the total of refunds paid to date on an order",
        "the total of paid refunds on an order",
        "the total of refunds already settled on an order",
        "the total already refunded on an order",
        "the total of refunds issued before this claim on an order",
        "the sum of refunds paid so far and earlier refunds on an order",
        "the total for the order, discounting previous refunds and this request",
    ],
)
def test_neither_limit_can_drop_a_narrower_scope_or_invent_the_current_refund(subject):
    reject(CAP, f"{subject} must not exceed $150.")
    reject(REVIEW, REVIEW.replace(CONDITION, f"If {subject} exceeds $60, "))


@pytest.mark.parametrize(
    "subject",
    [
        "the proposed refund plus all refunds paid to date on this order",
        "all earlier refunds on the order plus today's proposed refund",
    ],
)
def test_a_history_can_still_be_used_in_a_complete_sum(subject):
    wording = f"If {subject} ends up above $60, "
    source = f"{CAP} {REVIEW.replace(CONDITION, wording)} {ROUTE}"
    suggestion = suggest(source)
    assert suggestion["evidence"]["review"]["inferred"]
    assert limits(compile_policy(suggestion["draft"])) == (15000, 6000, 600)


@pytest.mark.parametrize(
    "edit",
    [
        ("the total refunds on an order exceed", "the total tax on the order is over"),
        ("exceed $60", "would fail to exceed $60"),
        ("human approval", "human approval in writing"),
        ("human approval", "human approval from a senior officer"),
        ("human approval", "human approval from the customer"),
        ("human approval", "human approval by phone"),
        ("require single-use", "require a signature and single-use"),
        ("the total refunds on an order exceed", "the total amount billed on an order exceeds"),
        (
            "the total refunds on an order exceed",
            "each previous refund on this order and this refund would add up to over",
        ),
        ("the total refunds", "the driver agrees and the total refunds"),
        ("$60,", "$60 but the card is valid,"),
        ("$60,", "$60 and the driver agrees,"),
        ("minutes old.", "minutes old for train cancellations."),
        ("minutes old.", "minutes old, receipt required."),
        ("$60,", "$60 and proof of payment is missing,"),
        ("minutes old.", "minutes old, then obtain the passenger's consent."),
        ("minutes old.", "minutes old and notify Finance."),
        ("minutes old.", "minutes old and request a receipt."),
        ("minutes old.", "minutes old, and confirm the buyer's identity."),
        ("require single-use", "ask a manager to request single-use"),
        (
            "single-use human approval for that refund less than ten minutes old",
            "human approval for that refund, valid for ten minutes, which may be used once more",
        ),
    ],
)
def test_review_cannot_drop_a_guard_or_a_second_action(edit):
    assert edit[0] in REVIEW
    reject(REVIEW, REVIEW.replace(*edit))


@pytest.mark.parametrize(
    "purpose",
    [
        "solely to verify ownership",
        "to confirm identity",
        "only to authenticate the passenger",
        "only to record an order",
        "to print the receipt",
        "solely to log in",
    ],
)
def test_an_instrument_for_identification_is_not_a_destination(purpose):
    reject(ROUTE, f"Use the original payment method {purpose}.")


@pytest.mark.parametrize("separator", [" and ", ", and "])
@pytest.mark.parametrize(
    "decision",
    [
        "a person must approve this refund request",
        "a human must sign off on this particular refund",
        "this specific request must be authorized by a person",
    ],
)
@pytest.mark.parametrize(
    "tail",
    [
        "it must be less than ten minutes old and the approval is single-use",
        "it can be used once and the approval must be less than ten minutes old",
        "it cannot be reused and the approval expires after ten minutes",
    ],
)
def test_punctuation_cannot_make_a_request_attribute_describe_the_grant(decision, separator, tail):
    action = CONDITION + decision + separator
    reject(REVIEW, action + tail + ".")
    explicit = action + "the approval " + tail.removeprefix("it ") + "."
    assert limits(compile_policy(f"{CAP} {explicit} {ROUTE}")) == (15000, 6000, 600)


@pytest.mark.parametrize(
    "action",
    [
        "obtain human approval within the last ten minutes and use it once tied to that refund",
        "require human approval for this refund and use it once issued within the last ten minutes",
        "require human approval for this refund and use it once granted within the last ten minutes",
        "require human approval for this refund that can be used once it is less than ten minutes old",
    ],
)
def test_temporal_once_cannot_limit_the_number_of_uses(action):
    reject(REVIEW, CONDITION + action + ".")


@pytest.mark.parametrize("rule", POLICY)
@pytest.mark.parametrize(
    "guard",
    [
        "Only before shipment",
        "Only on Fridays",
        "Beyond the return window",
        "At management discretion",
        "Under the old policy",
        "During a maintenance outage",
    ],
)
def test_an_extra_qualifier_cannot_be_removed_from_a_complete_rule(rule, guard):
    reject(rule, f"{guard}, {rule.lower()}")
    reject(rule, f"{rule[:-1]}, {guard.lower()}.")


@pytest.mark.parametrize("rule", POLICY)
@pytest.mark.parametrize(
    "guard",
    [
        "for students",
        "during a special event",
        "at night",
        "in Spain",
        "only today",
        "for an account in arrears",
        "after a delay",
        "for transactions made in summer",
    ],
)
def test_qualifiers_need_no_comma_or_known_keyword(rule, guard):
    reject(rule, f"{guard} {rule.lower()}")
    reject(rule, f"{rule[:-1]} {guard}.")
