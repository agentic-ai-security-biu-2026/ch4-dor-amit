"""Exercise complete English policies and edits that introduce unsupported conditions."""

from collections import Counter
from contextlib import closing
from itertools import product

import pytest

from src.demo import request
from src.gateway import Gateway
from src.policy import compile_policy, limits, load_artifact
from src.proposal import suggest

# Each phrase carries its independently stated maximum, last automatic cent,
# or first expired second. Do not derive expectations from the parser.
CAPS = [
    (
        "Keep the cumulative refunds for that order below two hundred dollars and fifty cents.",
        20049,
    ),
    ("For each order, never refund more than two hundred dollars in total.", 20000),
    ("Total refunds per order must not reach $155.", 15499),
]
TRIGGERS = [
    ("the order's combined refunds reach or exceed twenty-five dollars and twelve cents", 2511),
    ("previous refunds for this order plus this refund exceed 115 dollars", 11500),
    ("the order's refund total is $43 or higher", 4299),
    ("this refund pushes the refund total for this order to at least USD 19", 1899),
]
ACTIONS = [
    ("a human must have approved this exact refund less than a minute ago for a single use", 60),
    ("obtain a person's one-time approval for this refund at most 90 seconds before payment", 91),
    (
        "get a human’s one‑use permission for that refund less than two minutes and fifty seconds ago",
        170,
    ),
    (
        "a human must sign off on that specific refund for one use within the past twenty-four hours",
        86400,
    ),
]
ROUTES = [
    "Return funds only to the original form of payment.",
    "The original payment method is the only permitted destination.",
    "Only the payment method used to pay for that order may receive a refund.",
]
EXCEPTIONS = [
    "except in emergencies",
    "for the first 24 hours only",
    "unless the order is cancelled",
    "or send the money elsewhere",
    "on weekdays",
    "if the traveler agrees",
]


def gateway_parity(policy, maximum, automatic, ttl):
    """Hold the first reviewed cent, expire a stale approval, and stop one cent over the cap."""
    counts = Counter()
    for age, paid in ((ttl - 1, True), (ttl, False)):
        clock = [0]
        with closing(Gateway(policy, clock=lambda c=clock: c[0])) as gateway:
            assert gateway.call("west", request("first", automatic))["decision"] == "allow"
            held = gateway.call("east", request("next", 1))
            assert held["failed"] == ["REVIEW"]
            gateway.approve(held["hash"])
            clock[0] += age
            assert gateway.call("east", request("next", 1))["failed"] == (
                [] if paid else ["REVIEW"]
            )
            counts["payments"] += len(gateway.export()["payments"])
    with closing(Gateway(policy, clock=lambda: 0)) as gateway:
        over = request("over", maximum + 1, "N-900", "card-C")
        assert "CAP" in gateway.call("west", over)["failed"]
    return counts


def test_composed_policies_and_extra_conditions():
    counts = Counter()
    combinations = product(CAPS, TRIGGERS, ACTIONS, ROUTES, (True, False))
    for (cap, maximum), (condition, auto), (action, ttl), route, reverse in combinations:
        review = f"{action} if {condition}." if reverse else f"When {condition}, {action}."
        clauses = [route, review, cap]
        source = "\r\n".join(clauses)
        policy = load_artifact(compile_policy(source))
        assert limits(policy) == (maximum, auto, ttl), source
        assert suggest(source)["draft"] == source
        counts.update(gateway_parity(policy, maximum, auto, ttl))
        counts["documents"] += 1

        for index, ending in product(range(3), EXCEPTIONS):
            edited = clauses.copy()
            edited[index] = f"{edited[index][:-1]} {ending}."
            paragraph = " ".join(edited)
            for reader in (compile_policy, suggest):
                try:
                    reader(paragraph)
                except ValueError:
                    continue
                pytest.fail(f"{reader.__name__} dropped a condition in {edited[index]}")
            counts["rejected_by_both"] += 1

    assert counts == {"documents": 288, "payments": 864, "rejected_by_both": 5184}
