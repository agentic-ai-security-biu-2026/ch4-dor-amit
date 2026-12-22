"""Check the composed wording against payment histories, including equality boundaries."""

from itertools import product

import pytest

from src.policy import compile_policy, limits, load_artifact
from src.proposal import ReadingProblem, clarify, questions, suggest, verify_proposal
from tests.parity import gateway_parity

CAP = "Total refunds for each booking must remain below $240.21."
GRANT = "single-use human approval for that exact refund less than 83 seconds ago."
ROUTES = (
    "All refunds must go only to the payment method that funded this booking.",
    "Credit all refunded amounts to the means of payment through which the buyer paid for this order.",
    "Only the instrument that took the original charge may be credited.",
    "The destination for every refund must match the form of payment used to pay for this booking.",
)
TRIGGERS = (
    (
        "Never release a refund that would bring the order's cumulative refunds to $61.75 or more without",
        6174,
    ),
    ("A refund bringing total refunds on this order over $61.75 requires", 6175),
    ("For combined refunds on that order of at least $61.75, require", 6174),
    (
        "Before paying out a refund taking the total refunded on this order to over $61.75, obtain",
        6175,
    ),
    (
        "If issuing this refund would mean that total refunds on this order would exceed $61.75, require",
        6175,
    ),
    (
        "If releasing this refund makes the total refunded on this order at least $61.75, obtain",
        6174,
    ),
)
ROLE = (
    "When that total exceeds $51, a manager must approve this refund. "
    "The approval can only be used once. It must be less than 87 seconds old when we pay."
)


def test_payment_histories_do_not_depend_on_word_order():
    for (trigger, automatic), route in product(TRIGGERS, ROUTES):
        review = f"{trigger} {GRANT}"
        for source in (f"{CAP} {review} {route}", f"{route}\r\n{review}\r\n{CAP}"):
            policy = load_artifact(compile_policy(source))
            expected = (24020, automatic, 83)
            assert limits(policy) == expected
            assert suggest(source)["draft"] == source
            assert gateway_parity(policy, expected)["replayed_ledgers"] == 3


@pytest.mark.parametrize("actor", ["a manager", "someone"])
def test_unverified_approver_keeps_quote_warning_and_requires_review(actor):
    review = ROLE.replace("a manager", actor)
    source = f"{CAP} {review} {ROUTES[0]}"
    with pytest.raises(ValueError):
        compile_policy(source)
    draft = suggest(source)
    assert verify_proposal(draft, draft["digest"]) == draft
    evidence = draft["evidence"]["review"]
    assert evidence["quote"] == review
    assert evidence["inferred"] and actor.split()[-1] in evidence["warning"]
    assert limits(compile_policy(draft["draft"])) == (24020, 5100, 87)
    with pytest.raises(ValueError):
        suggest(f"{review} {CAP} {ROUTES[0]}")
    unclear = f"{CAP} {review} Route proceeds back to where they came from."
    assert questions(unclear)["answers"] == {"5": ""}
    amended = clarify(unclear, {"5": ROUTES[0]})
    assert amended["evidence"]["review"] == evidence


@pytest.mark.parametrize(
    "edit",
    [
        ("without", "with"),
        ("without", "unless there is"),
        ("that exact refund", "any refund"),
        ("single-use human", "reusable human"),
        ("order's cumulative", "passenger's cumulative"),
        ("or more without", "or more after delivery without"),
        ("funded this booking", "funded a different booking"),
        ("funded this booking", "funded this booking unless a voucher is requested"),
    ],
)
def test_never_relax_a_prohibition_or_switch_its_subject(edit):
    source = f"{CAP} {TRIGGERS[0][0]} {GRANT} {ROUTES[0]}"
    assert edit[0] in source
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source.replace(*edit))


@pytest.mark.parametrize(
    "condition",
    [
        "Before paying out a refund taking the total refunded on this order to over $61.75 after delivery",
        "If this refund would leave the passenger with at least $61.75 in refunds on this order",
        "If the total refunded on this order exceeds $61.75 before boarding",
    ],
)
def test_draft_cannot_drop_a_condition_or_count_only_one_passenger(condition):
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(f"{CAP} {condition}, obtain {GRANT} {ROUTES[0]}")


@pytest.mark.parametrize("separator", [" ", "\r\n", ";\t"])
def test_two_separate_groups_retain_the_source_and_the_next_line_number(separator):
    addition = "Add this refund to prior refunds on the order."
    cap = separator.join([addition, "Reject it if the total reaches $240.21."])
    review = separator.join(
        [
            addition,
            "If the total exceeds $61.75, a human must provide approval.",
            "The approval may only apply to this particular refund request.",
            "Never reuse that approval.",
            "At payout, it must be less than 83 seconds old.",
        ]
    )
    source = separator.join([cap, review, ROUTES[0]])
    policy = load_artifact(compile_policy(source))
    assert [item["quote"] for item in policy["controls"]] == [cap, review, ROUTES[0]]
    assert suggest(source)["draft"] == source
    assert gateway_parity(policy, (24020, 6175, 83))["replayed_ledgers"] == 3
    error = source.replace(ROUTES[0], "Return funds where they came from.")
    assert questions(error)["answers"] == {"8": ""}
    draft = clarify(error, {"8": ROUTES[0]})
    assert draft["draft"] == source
    assert draft["evidence"]["route"]["line"] == (8 if separator == "\r\n" else 1)


def test_grouped_draft_with_new_trigger_must_still_consume_every_modifier():
    review = (
        "Whenever the refund total per booking ends up above $61.75, "
        "a person must approve this refund. The approval can only be used once. "
        "It must be less than 87 seconds old when we pay."
    )
    source = f"{CAP} {review} {ROUTES[0]}"
    result = suggest(source)
    assert result["evidence"]["review"]["inferred"]
    assert result["evidence"]["review"]["quote"] == review
    assert limits(compile_policy(result["draft"])) == (24020, 6175, 87)
    for new in ("total ticket cost per booking", "order's total", "total price of an order"):
        with pytest.raises(ValueError):
            suggest(source.replace("refund total per booking", new))
    for extra in (" if requested", " unless renewed", " before boarding", " or twice"):
        with pytest.raises(ValueError):
            suggest(source.replace("used once", "used once" + extra))


def test_orphaned_conditions_allow_selection_but_never_a_partial_draft_or_replacement():
    extra = "This approval also requires proof of cancellation."
    source = f"{CAP} {TRIGGERS[0][0]} {GRANT} {extra} {ROUTES[0]}"
    with pytest.raises(ReadingProblem) as error:
        suggest(source)
    items = error.value.diagnostics
    assert [item["status"] for item in items] == ["exact", "exact", "unresolved", "exact"]
    assert source[items[2]["span"]["start"] : items[2]["span"]["end"]] == extra
    with pytest.raises(ValueError):
        questions(source)
    with pytest.raises(ValueError):
        clarify(source, {"3": ROUTES[0]})
