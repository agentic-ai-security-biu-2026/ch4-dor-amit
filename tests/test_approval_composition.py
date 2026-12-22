"""Check the same approval attributes in speech, a paragraph and separate instructions."""

from itertools import permutations

import pytest

from src.approval_english import approval_seconds
from src.policy import compile_policy, evaluate, limits, load_artifact

DECISION = "you need to obtain explicit human approval"
SCOPE = "that approval may only apply to this particular refund request"
USE = "never reuse that approval"
AGE = "the approval cannot be older than a minute and five seconds at payout"


def policy(approval):
    return (
        "Total refunds per order must not exceed $120.\r\n"
        f"If that total exceeds $80, {approval}.\r\n"
        "Use only the original payment method."
    )


@pytest.mark.parametrize("separator", [", and ", ". ", ".\r\n", "; "])
def test_obligation_and_its_three_attributes_are_each_needed_once(separator):
    for tail in permutations((SCOPE, USE, AGE)):
        parts = (DECISION, *tail)
        approval = separator.join(parts)
        artifact = load_artifact(compile_policy(policy(approval)))
        assert limits(artifact) == (12000, 8000, 66)
        assert artifact["controls"][1]["quote"] == f"If that total exceeds $80, {approval}."
        for age, failed in ((65, []), (66, ["REVIEW"])):
            assert (
                evaluate(artifact, projected_cents=8001, original=True, approval_age=age) == failed
            )
        for i in range(len(parts)):
            for changed in (parts[:i] + parts[i + 1 :], parts + (parts[i],)):
                with pytest.raises(ValueError):
                    compile_policy(policy(separator.join(changed)))


@pytest.mark.parametrize(
    "action, ttl",
    [
        (
            (
                "require human sign-off. That sign-off must be specific to this request. "
                "At payout, it must be under 52 seconds old. It may be used only once"
            ),
            52,
        ),
        (
            (
                "a human must provide authorization. The authorization must be specific to this refund. "
                "It is limited to a single use. It expires after three minutes"
            ),
            180,
        ),
        (
            (
                "require single-use approval from a person. "
                "That approval can only be used for this particular request. "
                "It must be used before it turns 50 seconds old"
            ),
            50,
        ),
        (
            (
                "this pending refund has to be signed off on by a human. "
                "You may only use that sign-off once. It must expire 45 seconds after it was given"
            ),
            45,
        ),
        (
            (
                "do not proceed without a human reviewer's permission for this refund. "
                "The age of the permission must be under three minutes when used. "
                "It may not be used a second time"
            ),
            180,
        ),
        (
            (
                "proceed only with a person's personal signoff for this exact refund, "
                "good for only one use and expiring a minute from the moment it is given"
            ),
            60,
        ),
        (
            (
                "get a human being to authorize this refund request. "
                "That authorization is not reusable and becomes invalid when it turns 90 seconds old"
            ),
            90,
        ),
        (
            (
                "you must have a human agent's single-use approval of the exact refund being issued, "
                "aged under fifteen minutes at payout"
            ),
            900,
        ),
    ],
)
def test_explicit_authority_and_lifetime(action, ttl):
    assert limits(compile_policy(policy(action))) == (12000, 8000, ttl)


@pytest.mark.parametrize(
    "replacement",
    [
        "a human supervisor must approve this refund",
        "someone must authorize this refund",
        "get authorization for this refund request by a person",
        "a human may grant approval for this refund",
        "proceed with or without a human's approval of this refund",
        "this refund request needs to be approved by a human or a machine",
        "a human needs to consider this refund",
        "get approval from a human for this order",
        "get approval from a person for any refund",
    ],
)
def test_a_real_approver_must_authorize_the_specific_refund(replacement):
    assert approval_seconds(f"{replacement}, {USE}, and {AGE}") is None


@pytest.mark.parametrize(
    "tail",
    [
        "It is not reusable. The approval expires after one minute",
        "You may only use that sign-off once. Its replacement cannot be used",
        "Never reuse it. That approval expires after one minute",
        "The approval may be used one time per day. It expires after one minute",
        "That sign-off can only be used once. It expires after one minute unless renewed",
        "That approval only applies to this refund. It expires after one minute",
        "Never reuse this approval. The refund request must expire after one minute",
        "That approval is limited to one use. The age of the request must be under a minute",
        "Never reuse this approval. It expires one minute after the refund is issued",
        "Never reuse this approval. It expires one minute after check-in",
        "Never reuse this approval. It is valid for a while",
        "Never reuse this approval. It must be under one minute old at boarding",
    ],
)
def test_continuations_cannot_switch_subjects_or_add_conditions(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a human must approve this exact refund. {tail}"))


@pytest.mark.parametrize(
    "clock",
    [
        "that must expire after five minutes",
        "which becomes invalid when it turns five minutes old",
        "aged under five minutes",
        "and it must have been granted within the past five minutes",
    ],
)
def test_a_relative_clause_on_the_refund_cannot_set_an_approval_age(clock):
    assert approval_seconds(f"a person has to approve this refund {clock}, and {USE}") is None


@pytest.mark.parametrize(
    "decision",
    [
        "you must have a person approve this refund",
        "a human is required to sign off on this exact refund",
        "this refund must be signed off by a human reviewer",
        "require that a person expressly authorize this request",
        "it is mandatory for a human to approve this refund",
    ],
)
@pytest.mark.parametrize(
    "timing, expiry",
    [
        ("At payout, the approval must be under 73 seconds old", 73),
        ("When the refund is issued, that approval cannot be older than 73 seconds", 74),
        ("At the time of payment, the age of that approval must be at most 73 seconds", 74),
        ("When we issue the refund, the approval must be no more than 73 seconds old", 74),
        ("That sign-off expires 73 seconds from the moment of human sign-off", 73),
        ("The approval is valid for 73 seconds from the moment a human signs off", 73),
    ],
)
def test_measure_age_on_the_named_grant(decision, timing, expiry):
    for use in ("It is single-use only", "It may only be used one time", "Use it at most once"):
        action = f"{decision}. {timing}. {use}"
        artifact = load_artifact(compile_policy(policy(action)))
        assert limits(artifact) == (12000, 8000, expiry)
        assert artifact["controls"][1]["quote"] == f"If that total exceeds $80, {action}."
        for age, expected in ((expiry - 1, []), (expiry, ["REVIEW"])):
            assert (
                evaluate(artifact, projected_cents=8001, original=True, approval_age=age)
                == expected
            )


@pytest.mark.parametrize(
    "tail",
    [
        "At payout, it must be under 73 seconds old. Never reuse that approval",
        "When the refund is issued, the request must be under 73 seconds old. Never reuse that approval",
        "When the refund is requested, that approval must be under 73 seconds old. Use it once",
        "At boarding, the approval cannot be older than 73 seconds. Use it once",
        "At payout, the approval must be under 73 seconds old at settlement. Use it once",
        "The approval expires 73 seconds from the moment of payout. Use it once",
        "The approval expires 73 seconds from the moment a human signs off on any refund. Use it once",
        "Never reuse that approval before it turns five minutes old",
        "That approval cannot be reused before it turns five minutes old",
        "The approval may be used once it is under five minutes old",
        "The approval may only be used once the approval is under five minutes old",
    ],
)
def test_timing_cannot_change_the_subject_or_qualify_a_prohibition(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"require human approval for this refund. {tail}"))


@pytest.mark.parametrize(
    "action",
    [
        "a person must approve this refund request and it must be under five minutes old. Never reuse that approval",
        "a person must approve this refund and it cannot be older than five minutes. Use that approval once",
        "require human approval. Never reuse that approval for this refund before it turns five minutes old",
        "require single-use human approval for this refund that must expire after five minutes",
    ],
)
def test_do_not_extract_age_or_scope_from_the_wrong_clause(action):
    with pytest.raises(ValueError):
        compile_policy(policy(action))
