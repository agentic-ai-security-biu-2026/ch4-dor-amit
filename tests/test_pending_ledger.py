"""Outstanding review requests contribute to the order limit without becoming payments."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from src.demo import SOURCE, request
from src.gateway import Gateway, replay_export
from src.io_utils import digest
from src.policy import compile_policy


@pytest.fixture
def policy():
    return compile_policy(
        "Total refunds per order must not exceed $300, including all paid refunds, "
        "all pending refunds and this request.\n"
        "If total refunds for an order would exceed $100.00, require one-time human "
        "approval for that exact refund within the last 5 minutes.\n"
        "Agents may refund only to the original payment method."
    )


def test_order_total_includes_unpaid_reviews_but_posts_only_this_payment(policy):
    with closing(Gateway(policy, clock=lambda: 0)) as gateway:
        gateway.call("west", request("paid", 2000))
        first, second = request("a", 20_000), request("b", 8000)
        held = gateway.call("west", first)
        other = gateway.call("east", request("other", 10_000, "N-340", "card-B"))
        assert other["decision"] == "allow" and other["pending_cents"] == 0

        # Without the first hold this would be automatic at exactly $100.
        small = gateway.call("east", second)
        assert small["failed"] == ["REVIEW"]
        assert small["pending_cents"] == 20_000 and small["projected_cents"] == 30_000
        assert "pending_cents" not in gateway.approve(held["hash"])
        blocked = gateway.call("east", request("extra", 1))
        assert blocked["failed"] == ["CAP", "REVIEW"]
        assert blocked["before_cents"] == blocked["after_cents"] == 2000
        assert blocked["pending_cents"] == 28_000

        paid = gateway.call("west", first)
        assert paid["decision"] == "allow" and paid["pending_cents"] == 8000
        assert paid["after_cents"] == 22_000 and paid["projected_cents"] == 30_000
        gateway.approve(small["hash"])
        last = gateway.call("east", second)
        assert last["pending_cents"] == 0 and last["after_cents"] == 30_000
        bundle = gateway.export()

    assert replay_export(bundle) == bundle["head"]
    assert [p["request_id"] for p in bundle["payments"]] == ["paid", "other", "a", "b"]
    receipt = bundle["events"][paid["seq"] - 1]
    assert (receipt["pending_cents"], receipt["projected_cents"]) == (8000, 30_000)


def test_expired_grant_and_new_review_count_once_and_exclude_the_retry(policy):
    now = 0
    with closing(Gateway(policy, clock=lambda: now)) as gateway:
        first = request("first", 21_000)
        gateway.approve(gateway.call("west", first)["hash"])
        now = 300
        extra = gateway.call("east", request("extra", 9001))
        assert extra["failed"] == ["CAP", "REVIEW"] and extra["pending_cents"] == 21_000
        retry = gateway.call("west", first)
        assert retry["failed"] == ["REVIEW"] and retry["pending_cents"] == 0
        second = gateway.call("east", request("second", 9000))
        assert second["failed"] == ["REVIEW"] and second["pending_cents"] == 21_000
        gateway.approve(retry["hash"])
        assert gateway.call("west", first)["after_cents"] == 21_000
        assert gateway.call("west", first)["failed"] == ["DUPLICATE"]
        replay_export(gateway.export())


def test_committed_balance_and_redacted_denials(policy):
    with closing(Gateway(policy, orders={"N-720": [15_000, "card-A"]})) as gateway:
        gateway.call("west", request("held", 11_000))
        blocked = gateway.call("west", request("extra", 4001))
        assert blocked["failed"] == ["REVIEW", "BALANCE"]
        denial = gateway.call("west", request("held", 1))
        assert denial["failed"] == ["BINDING"]
        assert not {"pending_cents", "projected_cents"} & denial.keys()


@pytest.mark.parametrize("field", ["pending_cents", "projected_cents"])
def test_replay_rejects_rehashed_projection(policy, field):
    with closing(Gateway(policy)) as gateway:
        gateway.call("west", request("held", 11_000))
        gateway.call("east", request("extra", 1))
        bundle = gateway.export()
    event = bundle["events"][-1]
    event[field] += 1
    del event["hash"]
    bundle["head"] = event["hash"] = digest(event)
    with pytest.raises(ValueError, match="Replay diverged"):
        replay_export(bundle)


def test_concurrent_writers_cannot_overbook_pending_capacity(policy, tmp_path):
    path = tmp_path / "ledger.sqlite"
    ready = Barrier(2, timeout=10)

    def submit(desk):
        with closing(Gateway(policy, path, clock=lambda: 0)) as gateway:
            ready.wait()
            return gateway.call(desk, request(desk, 16_000))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = sorted(pool.map(submit, ("west", "east")), key=lambda e: e["seq"])
    assert first["failed"] == ["REVIEW"]
    assert second["failed"] == ["CAP", "REVIEW"]
    with closing(Gateway(policy, path)) as reopened:
        assert replay_export(reopened.export()) == second["hash"]


def test_legacy_projection_and_receipt_hash_survive():
    legacy = compile_policy(SOURCE.read_text(encoding="utf-8"))
    with closing(Gateway(legacy, clock=lambda: 42)) as gateway:
        gateway.call("a", request("one", 11_000))
        paid = gateway.call("a", request("two", 5000))
        assert paid["decision"] == "allow"
        assert not {"pending_cents", "projected_cents"} & paid.keys()
        assert paid["hash"] == "995337873f56c6aa323332defac53858495bdd45b8057c796536a50bdb692618"
