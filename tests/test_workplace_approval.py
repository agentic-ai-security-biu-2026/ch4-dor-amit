"""A ban on late payment and a lifetime must produce the same expiry boundary."""

import pytest

from src.approval_english import approval_seconds, request_clock
from src.policy import compile_policy, evaluate, limits, load_artifact
from src.proposal import suggest


def policy(action):
    return (
        "Total refunds per order must not exceed $200. "
        f"If that total exceeds $65, {action}. "
        "Use only the original payment method."
    )


@pytest.mark.parametrize(
    "decision, use",
    [
        (
            "a human must first authorize the refund to be paid",
            "Only one use is permitted per authorization",
        ),
        (
            "we need a person to issue approval for the refund we are processing",
            "That approval may cover only one payout",
        ),
        (
            "this exact refund now under consideration requires a person's approval",
            "That approval is void upon first use",
        ),
    ],
)
@pytest.mark.parametrize(
    "clock, expiry",
    [
        ("Make the payment before the approval turns a minute and twelve seconds old", 72),
        ("Payment must occur before the approval is 72 seconds old", 72),
        ("Never send the money when the approval has reached the age of 72 seconds", 72),
        ("Do not release funds at least 72 seconds after the approval was given", 72),
        ("Never pay more than 72 seconds after approval", 73),
        ("At payment, 72 seconds must not yet have passed since approval", 72),
        ("At most 72 seconds may pass from approval to payout", 73),
        (
            "The approval is valid at payout only if at most 72 seconds have passed since it was given",
            73,
        ),
    ],
)
def test_payment_and_grant_must_be_the_two_endpoints(decision, use, clock, expiry):
    for first, second in ((use, clock), (clock, use)):
        action = f"{decision}. {first}. {second}"
        artifact = load_artifact(compile_policy(policy(action)))
        assert artifact["controls"][1]["quote"] == f"If that total exceeds $65, {action}."
        assert limits(artifact) == (20000, 6500, expiry)
        for age, failed in ((expiry - 1, []), (expiry, ["REVIEW"])):
            assert (
                evaluate(artifact, projected_cents=6501, original=True, approval_age=age) == failed
            )


@pytest.mark.parametrize(
    "tail, expiry",
    [
        ("Never reuse that sign-off or pay when it's more than 42 seconds old", 43),
        (
            "Use the sign-off only once and never send the money over 42 seconds after it was granted",
            43,
        ),
        ("Use that sign-off once. Pay it out less than 42 seconds after sign-off", 42),
        ("You can't reuse that sign-off or make payment if it is at least 42 seconds old", 42),
        ("Do not use that sign-off twice or pay with one that is older than 42 seconds", 43),
        (
            "This authority is good for one payout and expires 42 seconds after issue, so payment must precede expiry",
            42,
        ),
        (
            "The sign-off is for one payment only and must be valid at payout. It expires at 42 seconds old",
            42,
        ),
        ("That sign-off is yours to use only once. It lasts for only 42 seconds", 42),
    ],
)
def test_use_and_expiry_can_share_a_subject(tail, expiry):
    source = policy(f"have a human sign off on the exact refund being claimed. {tail}")
    assert limits(compile_policy(source)) == (20000, 6500, expiry)


@pytest.mark.parametrize(
    "tail",
    [
        "You can't reuse that approval or pay when the request is over 42 seconds old",
        "You can't reuse that approval or pay when it's under 42 seconds old",
        "You can't reuse that approval or pay when it's over 42 seconds old unless renewed",
        "You can't reuse that approval and pay when it's over 42 seconds old",
        "Only one use is permitted per agent. Pay before the approval turns 42 seconds old",
        "Only one use is permitted per approval per day. That approval expires at 42 seconds old",
        "The approval may cover a payout. Pay before the approval turns 42 seconds old",
        "The approval is for one payment only and must still be valid at payout",
        "The approval is for one payment. Never pay if the request has reached the age of 42 seconds",
        "The approval is for one payment. Make payment before it turns 42 seconds old",
        "Never reuse that approval. At most 42 seconds may pass from payment to approval",
        "Never reuse that approval. Never pay more than 42 seconds after filing",
        "Never reuse that approval. At check-in, 42 seconds must not yet have passed since approval",
        "Never reuse that approval. The approval is valid at boarding only if it is under 42 seconds old",
        "Never reuse that approval. The approval is valid at payout only if it is under 42 seconds old at settlement",
        "The approval is valid at payout only if it is under 42 seconds old and single-use",
        "The approval is for one use and must be valid at payment. It must be under 42 seconds old at settlement",
        "Never pay more than 42 seconds after it was issued. The approval is for one use",
        "Use the approval once. Pay it out less than 42 seconds after it was issued",
    ],
)
def test_no_ambiguous_counts_payments_or_clocks(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a person must approve this exact refund. {tail}"))


@pytest.mark.parametrize(
    "decision",
    [
        "someone must first authorize the refund to be paid",
        "a human supervisor must first authorize the refund to be paid",
        "we need a person to consider approval for the refund we are processing",
        "we need a person to issue approval for the order we are processing",
        "a person may grant approval for this refund",
    ],
)
def test_the_grant_must_be_required_from_an_explicit_person_for_one_refund(decision):
    with pytest.raises(ValueError):
        compile_policy(
            policy(f"{decision}. Never reuse that approval or pay when it's over a minute old")
        )


@pytest.mark.parametrize("payment", ["issue the refund", "pay it out", "make the payment"])
@pytest.mark.parametrize(
    "rule",
    [
        "do not reuse that approval or {} if it is at least 5 minutes old",
        "do not reuse that approval or {} more than 5 minutes after it was granted",
        "do not reuse that approval or {} more than 5 minutes after its issue",
        "use the approval once and {} less than 5 minutes after it was given",
        "use the approval once and check when we {} that it is under 5 minutes old",
        "use the approval once and when we {}, reject it if it is older than 5 minutes",
        "use the approval once and {} while it is under 5 minutes old",
    ],
)
def test_payment_object_cannot_become_the_approval_clock(payment, rule):
    action = "require human approval for this refund and " + rule.format(payment)
    assert request_clock(action)
    assert approval_seconds(action) is None
    with pytest.raises(ValueError):
        compile_policy(policy(action))


@pytest.mark.parametrize(
    "decision, expiry",
    [
        (
            "require human approval for this refund and never reuse that approval or issue the refund if the approval is at least five minutes old",
            300,
        ),
        (
            "a person must approve the refund we're working on. The approval can be used once and may be a minute old or less when the payout happens",
            61,
        ),
        (
            "obtain human permission for this refund. It must be unused, valid for one use only and under two minutes old at the instant of payment",
            120,
        ),
        (
            "a human must authorize the particular payment we're about to make. Use that authorization once. It must be valid when we pay and expires 35 seconds after issue",
            35,
        ),
        (
            "a person must approve this refund. Verify at payment that the one-use approval was issued no more than 39 seconds ago",
            40,
        ),
        (
            "require a human to approve this refund. Use that approval once, before it is four minutes old at payout",
            240,
        ),
    ],
)
def test_named_grant_specifies_age_and_use(decision, expiry):
    assert limits(compile_policy(policy(decision))) == (20000, 6500, expiry)


@pytest.mark.parametrize(
    "rule",
    [
        "Check at payment that the approval was given under 30 seconds ago",
        "Check at filing that the single-use approval was given under 30 seconds ago",
        "Check at payment that the single-use approval was given under 30 seconds before filing",
        "Check at payment that the single-use approval was issued under 30 seconds before settlement",
        "The approval must be unused and under 30 seconds old",
        "The approval must be unused, valid for two uses and under 30 seconds old",
    ],
)
def test_unused_alone_and_conflicting_reference_times_do_not_suffice(rule):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a human must approve this refund. {rule}"))


@pytest.mark.parametrize(
    "age, expiry",
    [
        ("can be two minutes old or less when we pay", 121),
        ("must still be valid at payment and expires after two minutes", 120),
    ],
)
def test_name_the_grant_after_a_request(age, expiry):
    start = "require single-use human approval for this request, and"
    assert approval_seconds(f"{start} it {age}") is None
    assert approval_seconds(f"{start} that approval {age}") == expiry


def test_a_proposed_reviewer_cannot_fix_an_ambiguous_age():
    source = policy(
        "a supervisor must approve the refund we are working on. "
        "Never reuse that approval or issue the refund if the approval is at least 5 minutes old"
    )
    with pytest.raises(ValueError):
        compile_policy(source)
    proposal = suggest(source)
    assert proposal["evidence"]["review"]["inferred"]
    assert limits(compile_policy(proposal["draft"])) == (20000, 6500, 300)
    with pytest.raises(ValueError):
        suggest(source.replace("if the approval is", "if it is"))
