"""The balance, the boundary and the evidence must agree across phrasings."""

from itertools import product

import pytest

from src.policy import compile_policy, limits, load_artifact
from src.proposal import clarify, questions, suggest, verify_proposal
from src.reading import interpret
from tests.parity import gateway_parity

CAP = "The total refunded on each order cannot ever exceed US$315.09."
GRANT = "require single-use human approval for this exact refund within the last 1 min 15 sec"
REVIEW = f"If the refund total on the order rises above $51.40, {GRANT}."
ROUTE = "Each refund goes back through the original payment method."


@pytest.mark.parametrize("marker", [".", ")"])
@pytest.mark.parametrize("join", ["\n", "\r\n"])
def test_lists_preserve_markers_wraps_lines_and_clarification_spans(marker, join):
    cap = f"  1{marker} {CAP}"
    review = (
        f"2{marker} If that total goes above $51.40,{join}  a person must sign off on "
        f"this exact refund. Use that sign-off once and only once.{join}"
        "Pay before a minute and 15 seconds have passed since the sign-off was given."
    )
    route = f"3{marker} {ROUTE}"
    text = join.join((cap, review, route))
    policy = load_artifact(compile_policy(text))
    assert [(c["line"], c["quote"]) for c in policy["controls"]] == [
        (1, cap),
        (2, review),
        (5, route),
    ]
    assert limits(policy) == (31509, 5140, 75)
    assert suggest(text)["draft"] == text
    original = text.replace(ROUTE, "Put it back where it came from.")
    assert questions(original)["answers"] == {"5": ""}
    revised = clarify(original, {"5": ROUTE})
    assert verify_proposal(revised, revised["digest"])["draft"] == text


@pytest.mark.parametrize("numbers", [("1.", "1.", "3."), ("2.", "3.", "4."), ("1.", "2)", "3.")])
def test_mixed_or_missing_list_markers_are_not_removed(numbers):
    doc = "\n".join(f"{n} {s}" for n, s in zip(numbers, (CAP, REVIEW, ROUTE), strict=True))
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(doc)


@pytest.mark.parametrize(
    "basis,pending",
    [
        ("For each order, sum up previous and proposed refunds", False),
        (
            "Calculate the total for the order by adding this request to all refunds paid so far",
            False,
        ),
        (
            "For each order, add up what we've already refunded and the amount we're about to refund",
            False,
        ),
        ("Add this refund to all refunds paid or awaiting payment on that order", True),
        (
            "The total per order consists of previous refunds, other open refunds and this request",
            True,
        ),
    ],
)
def test_joins_do_not_change_which_requests_count(basis, pending):
    for connector, limit in product(
        (". ", ", then ", " and "), ("keep it below", "never let that sum reach")
    ):
        cap = f"{basis}{connector}{limit} $315.10."
        text = f"{cap} {REVIEW} {ROUTE}"
        policy = load_artifact(compile_policy(text))
        assert policy["controls"][0]["quote"] == cap
        assert limits(policy) == (31509, 5140, 75)
        assert ("projection" in policy) == pending
        assert suggest(text)["draft"] == text
        choices = {
            "rules": ["cap"] * (2 if connector == ". " else 1) + ["review", "route"],
            "cap": "exclusive",
            "review": "above",
            "age": "under",
            "total": "pending" if pending else "paid",
        }
        assert interpret(text, choices)["draft"] == text
    assert (
        gateway_parity(policy, (31509, 5140, 75), include_pending=pending)["replayed_ledgers"] == 3
    )


@pytest.mark.parametrize(
    "trigger,automatic",
    [
        (
            "Every time a refund would leave the total refunded to the customer on this order at or above $51.40",
            5139,
        ),
        ("Any time more than $51.40 would have been paid back in total on this booking", 5140),
        ("When a booking will have $51.40 or more in cumulative refunds", 5139),
        ("If the total refunded for an order climbs beyond $51.40", 5140),
        ("If the order refund total is no less than $51.40", 5139),
    ],
)
def test_review_starts_on_the_correct_cent_with_either_clause_order(trigger, automatic):
    for review in (f"{trigger}, {GRANT}.", f"{GRANT} {trigger}."):
        source = f"{review} {CAP} {ROUTE}"
        assert limits(compile_policy(source)) == (31509, automatic, 75)
        assert suggest(source)["draft"] == source


def test_only_a_definition_with_an_explicit_subject_can_introduce_it():
    basis = "The refund total for this order means all previous refunds and this request."
    for review in (f"If it goes above $51.40, {GRANT}.", f"{GRANT} if that total exceeds $51.40."):
        text = f"{basis} {review} Keep that total under $315.10. {ROUTE}"
        policy = compile_policy(text)
        assert limits(policy) == (31509, 5140, 75)
        assert policy["controls"][1]["quote"] == f"{basis} {review}"
    with pytest.raises(ValueError):
        compile_policy(
            f"Add this refund to prior refunds on the order. If it exceeds $51.40, {GRANT}. {CAP} {ROUTE}"
        )


@pytest.mark.parametrize(
    "cap",
    [
        "Keep all refunds on this order to a combined maximum of $315.09.",
        "The refund ceiling is $315.09 across all requests for one booking.",
        "We cap refunds at $315.09 per booking. Include previous refunds and this request.",
        "For each order, count all prior refunds and this request. The hard ceiling is $315.09.",
        "The total of all refunds for one order is capped at $315.09 inclusive.",
    ],
)
def test_explicit_totals_are_required_even_for_simple_prices(cap):
    source = f"{cap} {REVIEW} {ROUTE}"
    assert limits(compile_policy(source)) == (31509, 5140, 75)
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(source.replace("$315.09", "$315.09 if requested"))


@pytest.mark.parametrize("link", [". If ", " and if "])
def test_decline_mixed_basis_even_on_a_denial(link):
    calculation = "Add this refund to prior refunds on the order"
    denial = "that total, including all other pending refunds, exceeds $300, reject the request."
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(f"{calculation}{link}{denial} {REVIEW} {ROUTE}")


@pytest.mark.parametrize(
    "phrase",
    [
        "the new amount",
        "this new amount",
        "the last refund",
        "the new total per person",
        "the total minus fees",
    ],
)
def test_a_new_request_or_a_different_total_cannot_inherit_the_order_scope(phrase):
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(f"{CAP} If {phrase} is over $51.40, {GRANT}. {ROUTE}")


def test_one_elapsed_day_is_the_largest_possible_exclusive_age():
    text = f"{CAP} {REVIEW} {ROUTE}".replace("1 min 15 sec", "one day")
    assert limits(compile_policy(text)) == (31509, 5140, 86400)
    for replacement in ("a business day", "two days", "one day and a second"):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(text.replace("one day", replacement))


@pytest.mark.parametrize(
    "question,last_free",
    [
        ("Will paying this request take that total beyond $51.40?", 5140),
        ("Would the refund push the order's cumulative refunds to $51.40 or more?", 5139),
        ("Will this refund bring the amount we've paid back on the order above $51.40?", 5140),
    ],
)
def test_a_question_needs_an_explicit_affirmative_instruction(question, last_free):
    decision = f"{question} If so, {GRANT}."
    source = f"{CAP} {decision} {ROUTE}"
    policy = compile_policy(source)
    assert limits(policy) == (31509, last_free, 75)
    assert policy["controls"][1]["quote"] == decision
    for opposite in ("If not", "If so and the order is new", "If possible", "Otherwise"):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(source.replace("If so", opposite))


@pytest.mark.parametrize(
    "limit,cap",
    [
        ("Stop if that comes to more than $119.", 11900),
        ("Stop if that would put us over $119.", 11900),
        ("We won't pay more than $119 altogether.", 11900),
        ("If the answer is $119 or more, don't make the payment.", 11899),
    ],
)
def test_short_limit_requires_an_immediately_preceding_calculation(limit, cap):
    calculation = "Before releasing a refund, add up this request and the amounts already refunded on the booking."
    text = f"{calculation} {limit} {REVIEW} {ROUTE}"
    assert limits(compile_policy(text)) == (cap, 5140, 75)
    for change in (
        text.replace(calculation, ""),
        text.replace("on the booking", "by this desk"),
        text.replace("this request", "this request minus tax"),
        text.replace("on the booking", "on the booking only if approved"),
    ):
        for read in (compile_policy, suggest):
            with pytest.raises(ValueError):
                read(change)


def test_reinforcing_sentences_must_apply_to_the_identical_refund_destination():
    text = f"{CAP} {REVIEW} {ROUTE} No other payment method is allowed."
    assert (
        compile_policy(text)["controls"][2]["quote"]
        == f"{ROUTE} No other payment method is allowed."
    )
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(text.replace("allowed.", "allowed unless the card expired."))


@pytest.mark.parametrize("role", ["someone", "somebody"])
def test_conversational_actor_is_flagged_for_confirmation(role):
    source = f"{CAP} If that total is over $51.40, {role} has to sign off on this exact refund. The sign-off is good for one use and must be under 75 seconds old at payment. {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(source)
    proposal = suggest(source)
    assert role in proposal["evidence"]["review"]["warning"]
    assert limits(compile_policy(proposal["draft"])) == (31509, 5140, 75)


def test_role_and_ambiguous_issuance_need_separate_warnings():
    text = f"{CAP} If that total exceeds $51.40, require a manager's one-use permission for this exact payment issued less than 75 seconds before payout. {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(text)
    draft = suggest(text)
    evidence = verify_proposal(draft, draft["digest"])["evidence"]["review"]
    assert "manager" in evidence["warning"] and "issuance time" in evidence["warning"]
    assert evidence["inferred"] and evidence["quote"] in text
    for extra in (" for premium orders", " if possible", " or delivery"):
        with pytest.raises(ValueError):
            suggest(text.replace("before payout", "before payout" + extra))
