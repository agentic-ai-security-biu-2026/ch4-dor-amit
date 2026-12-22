"""Check order aggregation, rejection boundaries and exclusive return destinations."""

from itertools import permutations, product
from random import Random

import pytest

from src.demo import SOURCE
from src.policy import compile_policy, limits, load_artifact
from src.proposal import clarify, suggest
from tests.parity import gateway_parity

CAP, REVIEW, ROUTE = SOURCE.read_text(encoding="ascii").splitlines()


def test_projected_totals_across_comparisons_layouts_and_grant_forms():
    """Generate boundaries first, independently of any decisions by the compiler."""
    rng = Random(494110290)
    documents = histories = edits = 0
    for closed, above, inclusive, form, sep, order in product(
        (False, True),
        (False, True),
        (False, True),
        range(3),
        (" ", "\r\n", "\n", "; "),
        permutations(range(3)),
    ):
        cap = rng.randrange(10, 71999)
        free = rng.randrange(1, cap)
        ttl = rng.randrange(3, 86400)
        top, threshold = cap + int(not closed), free + int(not above)
        ceiling = "be at most" if closed else "stay below"
        bound = "above" if above else "to at least"
        maximum = (
            f"For each booking, the total refunded must {ceiling} ${top // 100}.{top % 100:02d}."
        )
        condition = (
            "If adding the pending request to prior refunds for this booking would take "
            f"the total {bound} ${threshold // 100}.{threshold % 100:02d}, "
        )
        age = ("no more than " if inclusive else "less than ") + f"{ttl - inclusive} seconds"
        grant = (
            f"obtain single-use human approval for this exact refund issued {age} before payout.",
            (
                f"a person must approve this specific refund. The approval must be {age} old "
                "when we pay. It can only be used once."
            ),
            (
                "you must secure a human's approval, and the approval must apply only to this "
                "exact refund, and you must never reuse the approval, and the approval must "
                f"have been issued {age} before payout."
            ),
        )[form]
        route = "Credit back only the same payment method originally used to settle this order."
        clauses = [maximum, condition + grant.replace(". ", "." + sep), route]
        source = sep.join(clauses[i] for i in order)
        policy = compile_policy(source)
        assert suggest(source)["draft"] == source
        assert limits(policy) == (cap, free, ttl)
        documents += 1
        histories += gateway_parity(policy, (cap, free, ttl))["replayed_ledgers"]
        for old, new in (
            ("prior refunds", "later refunds"),
            ("adding", "subtracting"),
            ("approval", "optional approval"),
            ("this booking", "a different booking"),
            ("originally used", "never used"),
            ("Credit back", "Avoid crediting"),
        ):
            edited = source.replace(old, new)
            assert edited != source
            with pytest.raises(ValueError):
                compile_policy(edited)
            with pytest.raises(ValueError):
                suggest(edited)
            edits += 1
    assert (documents, histories, edits) == (576, 1728, 3456)


@pytest.mark.parametrize(
    "operand",
    [
        "later refunds for this order",
        "prior refunds for another booking",
        "previous refunds for a separate order",
        "future refunds on this booking",
        "all refunds for the customer",
        "prior purchases on this order",
        "the fare already paid for this order",
        "earlier receipts for the order",
        "only some previous refunds on the order",
        "prior refunds on the order and pending charges",
        "prior refunds and taxes for this order",
        "prior refunds in June on this order",
        "previous refunds on the order plus service fees",
    ],
)
@pytest.mark.parametrize("opening", ["adding the pending request to", "the pending request plus"])
def test_a_known_comparison_cannot_conceal_other_operands(operand, opening):
    trigger = f"If {opening} {operand} would take the total above $100.00"
    for action, replacement, other in (
        (REVIEW.split(", ")[1], REVIEW, CAP),
        ("reject the refund.", CAP, REVIEW),
    ):
        condition = trigger if other == CAP else trigger.replace("$100.00", "$500.00")
        source = f"{other} {condition}, {action} {ROUTE}"
        with pytest.raises(ValueError):
            compile_policy(source)
        with pytest.raises(ValueError):
            suggest(source)
        with pytest.raises(ValueError):
            clarify(source, {"2": replacement})


@pytest.mark.parametrize(
    "history", ["those already paid", "the earlier ones", "all earlier refunds"]
)
def test_an_earlier_refund_can_be_named_by_a_plural_reference(history):
    text = (
        f"{CAP} For this order, add this refund to {history} and, if the total exceeds "
        f"$100.00, {REVIEW.split(', ')[1]} {ROUTE}"
    )
    record = suggest(text)
    assert limits(compile_policy(record["draft"])) == (50000, 10000, 300)
    assert (record["draft"] == text) == (history == "all earlier refunds")
    with pytest.raises(ValueError):
        suggest(text.replace("add this refund", "add the ticket price"))


@pytest.mark.parametrize(
    ("sentence", "last_cent"),
    [
        ("Each order has a cumulative refund cap of $201.04.", 20104),
        ("The ceiling on total refunds per order is USD 201.04.", 20104),
        ("At most $201.04 may be refunded in all on any single order.", 20104),
        ("Across all refunds, at most $201.04 may be returned on the same order.", 20104),
        ("Use $201.04 as the most agents may refund in total for each order.", 20104),
        ("The maximum amount refundable for any order, counting past refunds, is $201.04.", 20104),
        ("Refunds are capped at $201.04 per order, including all earlier refunds.", 20104),
        (
            "Allow up to $201.04 in aggregate refunds for the same order, including this request.",
            20104,
        ),
        (
            "With this request included, combined refunds on each order must fall short of $201.04.",
            20103,
        ),
        ("Even with approval, all refunds on an order together must remain below $201.04.", 20103),
        (
            "Total refunds for each order must not exceed $201.04, even if a manager approves.",
            20104,
        ),
        (
            "The sum of the pending refund and all earlier refunds on an order cannot reach $201.04.",
            20103,
        ),
        (
            "After adding this refund to prior refunds on this order, allow no more than $201.04.",
            20104,
        ),
        (
            "Refunds on an order may add up to two hundred and one dollars and four cents at most.",
            20104,
        ),
    ],
)
def test_scope_and_equality_are_preserved(sentence, last_cent):
    text = f"{ROUTE} {sentence} {REVIEW}"
    policy = load_artifact(compile_policy(text))
    assert limits(policy) == (last_cent, 10000, 300)
    assert policy["controls"][0]["quote"] == sentence
    assert suggest(text)["draft"] == text


def test_denying_a_projected_amount_reverses_the_equality_point():
    # The reference is the last allowed total, even with a matching approval.
    boundaries = [
        ("Reject any refund that would push the order's cumulative refunds above $251.", 25100),
        (
            "Reject any refund that would push the order's cumulative refunds to $251 or more.",
            25099,
        ),
        ("Do not pay the refund if combined refunds on this order would exceed $251.", 25100),
        ("Do not pay the refund if combined refunds on this order would reach $251.", 25099),
        (
            "Count this refund with prior refunds for the same order and decline any total above $251.",
            25100,
        ),
        (
            "Count this refund with prior refunds for the same order and decline any total of at least $251.",
            25099,
        ),
        (
            "Add this refund to past refunds on the order and refuse it if the result exceeds $251.",
            25100,
        ),
        (
            "Add this refund to past refunds on the order and refuse it if the result is $251 or more.",
            25099,
        ),
    ]
    routes = [
        "Do not return any part of a refund to any payment method other than the one originally used.",
        "The original means of payment is the only place a refund can go.",
        "Use no payment instrument other than the one used for the transaction.",
        "Agents may send every refund only through the original payment method.",
    ]
    for (cap, last_cent), route in product(boundaries, routes):
        text = f"{route} {cap} {REVIEW}"
        policy = load_artifact(compile_policy(text))
        expected = (last_cent, 10000, 300)
        assert limits(policy) == expected
        assert suggest(text)["draft"] == text
        assert gateway_parity(policy, expected)["replayed_ledgers"] == 3


@pytest.mark.parametrize(
    "sentence",
    [
        "Reject each individual refund that would exceed $250 on its order.",
        "Do not pay the refund if the previous refunds on the order exceed $250.",
        "Reject any refund that would take the order's total refunds to $250.",
        "Reject any refund that would take the order's total refunds above $250 or more.",
        "Decline a refund if the total would reach $250.",
        "Add this refund to previous refunds for the customer and decline any total above $250.",
        "Add a pending payment to earlier refunds on the order and decline any total above $250.",
        "Count this refund with the last refund on the order and decline any total above $250.",
        "Refunds for each order may total $250 at most for the next month.",
        "Keep the combined refunds on each order under $250 excluding this payment.",
        "The maximum individual refund amount per order is $250.",
        "With approval, the total refunded on each order cannot exceed $250.",
        "All refunds on an order together must remain below $250 unless a manager agrees.",
        "All refunds on an order together must remain below $250 even after departure.",
    ],
)
def test_a_single_request_or_other_qualifier_cannot_replace_a_cumulative_cap(sentence):
    text = f"{sentence} {REVIEW} {ROUTE}"
    with pytest.raises(ValueError):
        compile_policy(text)
    with pytest.raises(ValueError):
        suggest(text)


@pytest.mark.parametrize(
    "sentence",
    [
        "Only agents may send every refund to the original payment method.",
        "Agents may send every refund to the original payment method.",
        "Use the original payment method only if available.",
        "Use no payment method other than the one most recently used.",
        "Never return the funds to the original form of payment.",
        "Never send a refund anywhere except the original payment method or a voucher.",
        "Pay the money back the same way a different order was paid.",
        "Only the original payment method may receive a refund on weekends.",
        "The customer prefers the original means of payment.",
        "The original payment method is one destination.",
    ],
)
def test_permission_preference_or_exception_does_not_require_the_original_destination(sentence):
    text = f"{CAP} {REVIEW} {sentence}"
    with pytest.raises(ValueError):
        compile_policy(text)
    with pytest.raises(ValueError):
        suggest(text)


def test_a_projected_total_can_trigger_either_rejection_or_human_review():
    # Cross different statements of the balance, including explicit addition
    # and a reference to the sum defined in the same sentence.
    conditions = [
        ("If this refund would leave the order with $49.10 or more in total refunds", 4909),
        ("If the prior refunds on the order plus this refund come to $49.10 or more", 4909),
        ("Once this booking's refunds add up to $49.10 or more", 4909),
        ("If total refunds on the booking exceed $49.10", 4910),
        (
            (
                "If adding the pending request to prior refunds for this booking would take "
                "the total above $49.10"
            ),
            4910,
        ),
        (
            (
                "Add the requested refund to all earlier refunds on one order and, "
                "if the total reaches $49.10"
            ),
            4909,
        ),
    ]
    for (deny, last), (review, automatic) in product(conditions, repeat=2):
        cap = deny.replace("$49.10", "$149.10") + ", reject the refund."
        action = "require a human's single-use permission for this refund less than 71 seconds ago."
        source = f"{review} {action} {ROUTE} {cap}"
        policy = load_artifact(compile_policy(source))
        assert policy["controls"][0]["quote"] == cap
        expected = last + 10000, automatic, 71
        assert limits(policy) == expected
        assert suggest(source)["draft"] == source
        assert gateway_parity(policy, expected)["replayed_ledgers"] == 3


@pytest.mark.parametrize(
    "cap, last",
    [
        ("For each order, the total refunded must be at most $300.05.", 30005),
        ("Total refunds on a booking must never exceed $300.05.", 30005),
        ("Each order's total refunds must not reach $300.05 or more.", 30004),
        ("Never let the total amount refunded on this booking reach $300.05.", 30004),
        ("All refunds on this order cannot add up to $300.05 or more.", 30004),
        (
            "The proposed refund plus everything already refunded on that order must not exceed $300.05.",
            30005,
        ),
        (
            "Count this refund along with previous refunds on this order, then keep the resulting total below $300.05.",
            30004,
        ),
        ("If the total paid back on a booking is $300.05 or more then refuse the refund.", 30004),
    ],
)
def test_booking_means_one_complete_order(cap, last):
    policy = compile_policy(f"{cap} {REVIEW} {ROUTE}")
    assert limits(policy) == (last, 10000, 300)


@pytest.mark.parametrize(
    "condition",
    [
        "If all previous refunds on this booking exceed $49",
        "If the last refund on this order plus this refund exceeds $49",
        "If a refund would leave the passenger with more than $49 in refunds",
        "If the agent's refunds on this order exceed $49",
        "If previous refunds on this booking plus a pending payment exceed $49",
        "If the total for the booking is $49 or more",
        "If the refund on any one booking exceeds $49",
        "If this booking's refunds add up to $49 or more before the requested refund",
    ],
)
def test_extra_scope_or_wrong_arithmetic_is_not_a_trigger(condition):
    for consequence in ("reject the refund.", REVIEW.split(", ")[1]):
        with pytest.raises(ValueError):
            compile_policy(
                f"{condition}, {consequence} {ROUTE} "
                + (CAP if "require" in consequence else REVIEW)
            )
