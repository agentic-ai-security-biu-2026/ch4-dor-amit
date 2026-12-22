"""A lifetime, an elapsed-time limit and a check at payment refer to the same grant."""

from itertools import permutations

import pytest

from src.approval_english import approval_seconds
from src.policy import compile_policy, evaluate, limits, load_artifact
from src.proposal import suggest


def policy(action):
    return (
        "Total refunds per order must not exceed $140.\n"
        f"If that total exceeds $62, {action}.\n"
        "Use only the original payment method."
    )


@pytest.mark.parametrize(
    "use",
    [
        "Use that sign-off once and only once",
        "The sign-off may not be re-used",
        "Only one use of that sign-off is allowed",
        "The sign-off permits at most one use",
    ],
)
@pytest.mark.parametrize(
    "clock, expiry",
    [
        ("Check at payout that the sign-off is no older than 71 seconds", 72),
        ("By the time we release funds, the sign-off must be under 71 seconds old", 71),
        ("No more than a minute and 11 seconds may elapse between sign-off and payment", 72),
        ("Payment must be made less than 71 seconds after the sign-off was given", 71),
        ("Pay before 71 seconds have passed since the sign-off", 71),
        ("The sign-off remains valid for a minute and eleven seconds", 71),
        ("Only release funds if the sign-off is under 71 seconds old", 71),
        ("At payout, the age of the sign-off must not exceed 71 seconds", 72),
    ],
)
def test_age_in_both_orders_at_the_last_valid_and_first_invalid_second(use, clock, expiry):
    decision = "you need to get a human approver to sign off on the refund we're about to issue"
    for first, second in ((use, clock), (clock, use)):
        action = f"{decision}. {first}. {second}"
        source = policy(action)
        artifact = load_artifact(compile_policy(source))
        assert suggest(source)["draft"] == source
        assert artifact["controls"][1]["quote"] == f"If that total exceeds $62, {action}."
        assert limits(artifact) == (14000, 6200, expiry)
        for age, failed in ((expiry - 1, []), (expiry, ["REVIEW"])):
            assert (
                evaluate(artifact, projected_cents=6201, original=True, approval_age=age) == failed
            )


def test_scope_use_and_age_cannot_substitute_for_each_other():
    decision = "approval must come from a person"
    scope = "the approval must apply exclusively to this refund"
    use = "the approval is only valid for one use"
    age = "pay no more than three minutes after approval"
    for order in permutations((scope, use, age)):
        parts = (decision, *order)
        assert limits(compile_policy(policy(". ".join(parts)))) == (14000, 6200, 181)
        for i, part in enumerate(parts):
            assert approval_seconds(", and ".join(parts[:i] + parts[i + 1 :])) is None
            assert approval_seconds(", and ".join((*parts, part))) is None


@pytest.mark.parametrize(
    "action, expiry",
    [
        (
            (
                "require a human to grant explicit, single-use permission for precisely this refund. "
                "The permission lasts an hour"
            ),
            3600,
        ),
        (
            (
                "require a human decision approving that specific refund for a single use. "
                "Verify upon payout that the approval is under seven minutes old"
            ),
            420,
        ),
        (
            (
                "require human-issued authorization for this refund and no other. "
                "It can be used for one payout only. "
                "It must be not more than 79 seconds old at the point when we release the funds"
            ),
            80,
        ),
        (
            (
                "a person must authorize the exact refund for one use, "
                "with the authorization less than 57 seconds old upon payout"
            ),
            57,
        ),
        (
            (
                "a human must approve this request before payout. "
                "That approval allows just one use and ceases to be valid 30 minutes after approval"
            ),
            1800,
        ),
        (
            (
                "get a person's one-use consent for this specific refund. "
                "Accept it at payment only while it is less than four minutes old"
            ),
            240,
        ),
        (
            (
                "a human must authorize each refund individually with a one-time authorization "
                "no more than a minute old"
            ),
            61,
        ),
        (
            (
                "require a human to issue a single-use approval for this specific request "
                "less than 82 seconds before the refund is made"
            ),
            82,
        ),
    ],
)
def test_issuer_and_scope_can_precede_a_separate_clock(action, expiry):
    assert limits(compile_policy(policy(action))) == (14000, 6200, expiry)


@pytest.mark.parametrize(
    "clock",
    [
        "The request remains valid for two minutes",
        "The approval lasts two minutes from the time the request is filed",
        "Check at boarding that the approval is no older than 66 seconds",
        "Check at payout that the approval is no older than 66 seconds at settlement",
        "Accept it at payout only if it is under one hour old when we release the money",
        "Only pay if the refund is under one minute old",
        "Check when we release funds that the approval is at least a minute old",
        "Payment must be made no more than an hour after the request was received",
        "At least six minutes may elapse between approval and payment",
        "Less than an hour may elapse between payment and approval",
        "Pay before six minutes have passed since boarding",
        "Pay less than a minute after the order was placed",
        "Pay before two minutes have passed since approval unless renewed",
        "The approval lasts a minute or until the supervisor says otherwise",
    ],
)
def test_the_clock_has_two_fixed_endpoints_and_no_exceptions(clock):
    action = f"a human must approve this particular request. Use the approval once. {clock}"
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(policy(action))


@pytest.mark.parametrize(
    "action",
    [
        "a human may approve this refund. The approval allows one use",
        "approval must come from a bot for this refund. Use the approval once",
        "a person must authorize this order. Only one use of the authorization is allowed",
        "a human must approve this refund. The approval allows one use per day",
        "a human must approve this refund. The approval permits at most one use by each cashier",
        "a human must approve this refund. Never re-use the approval unless the passenger asks",
        "a human must approve this refund. It allows one use",
        "a person must approve this refund. It may be used for one payout only",
    ],
)
def test_new_clocks_still_need_a_mandatory_human_decision_and_one_use(action):
    with pytest.raises(ValueError):
        compile_policy(
            policy(f"{action}. No more than 30 seconds may pass between approval and payout")
        )


def test_ambiguous_lifetime_does_not_refer_to_a_request():
    ambiguous = "obtain single-use human approval for this request and it is valid for two minutes"
    assert approval_seconds(ambiguous) is None
    assert approval_seconds(ambiguous.replace("it is", "that approval is")) == 120


@pytest.mark.parametrize(
    "lifetime",
    [
        "lasts for 5 minutes",
        "lasts five minutes",
        "is valid for 5 minutes",
        "is only good for five minutes",
        "expires after five minutes",
    ],
)
def test_a_relative_clause_on_the_refund_cannot_establish_a_grant_lifetime(lifetime):
    decision = "require single-use human approval for this refund"
    for relative in (" that ", ", which "):
        ambiguous = policy(decision + relative + lifetime)
        for reader in (compile_policy, suggest):
            with pytest.raises(ValueError):
                reader(ambiguous)
    named = policy(f"{decision}. The approval {lifetime}")
    assert limits(compile_policy(named)) == (14000, 6200, 300)
    assert suggest(named)["draft"] == named


@pytest.mark.parametrize("grant", ["okay", "go-ahead", "approval"])
@pytest.mark.parametrize(
    "decision",
    [
        "we’ll need a human’s {grant} for this particular refund",
        "a person has to give the {grant} for this specific payout",
        "have a human reviewer give the {grant} for the refund we’re about to issue",
    ],
)
@pytest.mark.parametrize(
    "tail, ttl",
    [
        ("Use that {grant} once and pay while it’s still under 81 seconds old", 81),
        (
            (
                "The {grant} is spent once we use it. "
                "By the time we pay it can’t be more than 81 seconds old"
            ),
            82,
        ),
        (
            (
                "The {grant} must be under 81 seconds old when payment occurs. "
                "It is consumed as soon as you use it"
            ),
            81,
        ),
    ],
)
def test_conversational_decision_and_limits_preserve_source_and_boundary(
    grant, decision, tail, ttl
):
    source = policy(f"{decision}. {tail}".format(grant=grant))
    artifact = load_artifact(compile_policy(source))
    assert suggest(source)["draft"] == source
    assert limits(artifact) == (14000, 6200, ttl)
    assert artifact["controls"][1]["quote"] == source.splitlines()[1]
    for age, failed in ((ttl - 1, []), (ttl, ["REVIEW"])):
        assert evaluate(artifact, projected_cents=6201, original=True, approval_age=age) == failed


@pytest.mark.parametrize(
    "tail",
    [
        "Don’t reuse that okay or pay with one that’s a minute old or older",
        "We can’t use that okay a second time or release funds with one that’s 60 seconds old or older",
        "Use their okay just once and before it’s a minute old",
        "Use that okay only once. If it’s already 60 seconds old when it’s time to pay, don’t use it",
        "That okay is usable once. If it’s already one minute old at payout, it’s too late to use it",
        "Their okay is single-use and expires a minute after issue, and must be valid when we pay",
        "That okay’s good for a single use. The okay’s age must be under a minute at payment",
    ],
)
def test_okay_as_a_verb_requires_a_named_grant_for_the_clock(tail):
    source = policy(f"a human needs to okay this particular payment. {tail}")
    assert limits(compile_policy(source)) == (14000, 6200, 60)


@pytest.mark.parametrize(
    "decision",
    [
        "we'll need somebody's okay for this particular refund",
        "someone must give the go-ahead for this exact refund",
        "get a shift supervisor's go-ahead for this request",
        "a person could okay this particular refund",
        "a person has to give the go-ahead for the whole order",
        "an agent must okay this particular payment",
        "a human must okay the original payment",
    ],
)
def test_conversational_idioms_still_require_a_person_and_an_exact_refund(decision):
    with pytest.raises(ValueError):
        compile_policy(policy(f"{decision}. Use that approval once and before it's 28 seconds old"))


@pytest.mark.parametrize(
    "tail",
    [
        "Use it once and pay while it's still less than 28 seconds old",
        "Use that okay once it's under 28 seconds old",
        "Use that okay once. If it's already 28 seconds old at check-in, it's too late to use it",
        "Use that okay once and pay while the request is still under 28 seconds old",
        "Use that okay once and pay while it's still under 28 seconds old unless we're busy",
        "Don't reuse that okay or pay with one that's 28 seconds old or younger",
        "Don't reuse that okay or pay with a request that's 28 seconds old or older",
        "That okay is spent once we use it. It can't be more than 28 seconds old when we queue it",
    ],
)
def test_an_okay_verb_cannot_supply_an_antecedent_or_change_the_clock(tail):
    with pytest.raises(ValueError):
        compile_policy(policy(f"a human must okay this refund. {tail}"))


@pytest.mark.parametrize("scope", ["this specific payment", "this proposed payout", "this request"])
def test_the_specific_payment_is_not_the_clock(scope):
    decision = f"require a human's one-time okay for {scope}"
    assert approval_seconds(f"{decision}, and it can't be more than 59 seconds old") is None
    assert approval_seconds(f"{decision}, and that okay can't be more than 59 seconds old") == 60
