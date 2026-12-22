"""Every paraphrase has to preserve the same payment boundary and audit quote."""

import pytest

from src.policy import compile_policy, limits, load_artifact
from src.proposal import ReadingProblem, suggest
from tests.parity import gateway_parity

CAP = "Total refunds per booking must not exceed $312.50."
ACTION = (
    "a human must approve this specific refund. The approval can be used only once "
    "and must be less than 85 seconds old when we pay."
)
ROUTE = "Send refunds only to the original payment method."


@pytest.mark.parametrize(
    "lead, auto",
    [
        ("Would the total refunded on this booking exceed $81.75? If yes, ", 8175),
        ("Is that total at least $81.75? If so, ", 8174),
        ("Does this refund put the total for the booking over $81.75? If yes, ", 8175),
        ("If this would bring the total refunded on the booking above $81.75, ", 8175),
        ("In the event that the combined refunds on this booking go above $81.75: ", 8175),
        ("A cumulative total of $81.75 or more means that ", 8174),
        ("Should that sum exceed $81.75, ", 8175),
        ("For any total over $81.75, ", 8175),
        ("If adding this refund brings the total refunded per booking to $81.75 or higher, ", 8174),
        ("If the total after adding this refund is over $81.75, ", 8175),
        ("For a new cumulative refund total of at least $81.75 on a booking, ", 8174),
        ("Will this refund take the booking past $81.75 in refunds? Then ", 8175),
        ("Starting at $81.75 in combined refunds for the booking, ", 8174),
        (
            "If we will have paid back more than $81.75 for the booking once this refund goes through, ",
            8175,
        ),
        ("If the refund total for this booking, this request included, exceeds $81.75, ", 8175),
        ("For a booking where this payment would bring total refunds above $81.75, ", 8175),
    ],
)
def test_conversational_condition_is_a_real_payment_rule(lead, auto):
    source = f"{CAP}\n{lead}{ACTION}\n{ROUTE}"
    artifact = load_artifact(compile_policy(source))
    assert artifact["controls"][1]["quote"] == lead + ACTION
    assert artifact["controls"][1]["line"] == 2
    assert suggest(source)["draft"] == source
    assert limits(artifact) == (31250, auto, 85)
    assert gateway_parity(artifact, (31250, auto, 85))["payments"] == 4


@pytest.mark.parametrize(
    "lead",
    [
        "Would the total refunded on this booking exceed $81.75? If not, ",
        "Is that total at least $81.75? If possible, ",
        "Does this refund put the total for the customer over $81.75? If yes, ",
        "Would the order price be over $81.75? If so, ",
        "Does the last refund exceed $81.75? If yes, ",
        "A cumulative total of $81.75 or more may mean that ",
        "A cumulative total of $81.75 or more means that if staff are available, ",
        "If the total excluding this refund goes above $81.75, ",
        "Should that sum exceed $81.75 on weekends, ",
        "For any total over $81.75 per agent, ",
        "If the total after adding this refund is over $81.75 but below $90, ",
        "If this refund raises the booking's refund total at least $81.75, ",
        "If this refund lifts total refunds for this order at least $81.75, ",
    ],
)
def test_nearby_exceptions_and_different_scopes_are_not_drafts(lead):
    for read in (compile_policy, suggest):
        with pytest.raises(ValueError):
            read(f"{CAP} {lead}{ACTION} {ROUTE}")


@pytest.mark.parametrize(
    "lead", ["Is that total at least $81.75? If so, ", "For any total over $81.75, "]
)
def test_short_total_must_be_defined_first(lead):
    with pytest.raises(ValueError):
        compile_policy(f"{lead}{ACTION} {ROUTE} {CAP}")


@pytest.mark.parametrize("actor", ["a member of staff", "the person handling approvals"])
def test_specific_reviewer_is_a_warning_not_a_proven_authority(actor):
    source = f"{CAP} If the total reaches $81.75, {ACTION} {ROUTE}".replace("a human", actor)
    with pytest.raises(ValueError):
        compile_policy(source)
    review = suggest(source)
    assert "job titles" in review["evidence"]["review"]["warning"]
    assert limits(compile_policy(review["draft"])) == (31250, 8174, 85)


def test_unbound_reference_cannot_decide_a_cap_or_an_approval():
    for rule in (
        f"If that leaves the booking above $81.75 in refunds, deny it. If that total exceeds $40, {ACTION}",
        f"If this would bring total refunds per booking over $81.75, {ACTION.replace('refund', 'request')} {CAP}",
    ):
        with pytest.raises(ValueError):
            compile_policy(f"{rule} {ROUTE}")


def test_trigger_can_follow_obligation_without_reversing_implication():
    source = (
        "Single-use human approval for this refund is mandatory from a booking refund "
        "total of $81.75 upward. The approval must be under 85 seconds old at payout. "
        f"{CAP} {ROUTE}"
    )
    assert limits(compile_policy(source)) == (31250, 8174, 85)
    with pytest.raises(ValueError):
        compile_policy(source.replace("mandatory from", "mandatory only from"))


@pytest.mark.parametrize("first,second", [(CAP, ROUTE), (ROUTE, CAP)])
def test_independent_instructions_keep_their_own_source_spans(first, second):
    left, right = "• " + first[:-1], second.lower()
    source = f"{left},\n  and {right}\n• Should that sum exceed $81.75, {ACTION}"
    artifact = compile_policy(source)
    assert limits(artifact) == (31250, 8175, 85)
    assert {(rule["line"], rule["quote"]) for rule in artifact["controls"]} == {
        (1, left),
        (2, right),
        (3, source.splitlines()[-1]),
    }
    assert suggest(source)["draft"] == source
    for changed in (
        source.replace("and ", "or ", 1),
        source.replace("and ", "and if possible, ", 1),
        source.replace("• ", "• If the customer agrees, ", 1),
        source.replace("81.75", "81•75"),
    ):
        for reader in (compile_policy, suggest):
            with pytest.raises(ValueError):
                reader(changed)


def test_separate_unresolved_time_and_threshold_are_questions_only():
    first = "When that total is around $81.75, call a human about the refund."
    second = "Use their decision within 85 seconds."
    with pytest.raises(ReadingProblem) as failure:
        suggest(f"{CAP} {first} {second} {ROUTE}")
    left, right = failure.value.diagnostics[1:3]
    assert left["status"] == right["status"] == "unresolved"
    assert "exactly $81.75" in left["questions"][0]
    assert "exactly 85 seconds" in left["questions"][1]
    assert not {"rule", "cents", "operator", "seconds"} & left.keys()
    for text in (
        f"{CAP} {first} {ROUTE} {second}",
        f"{CAP} {first} {second} Or wait 90 seconds. {ROUTE}",
    ):
        with pytest.raises(ReadingProblem) as rejected:
            suggest(text)
        assert all("questions" not in item for item in rejected.value.diagnostics)
