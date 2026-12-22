"""Operator cancellation closes one unpaid request and releases its reservation."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from src.demo import request
from src.gateway import Gateway, replay_export
from src.io_utils import digest
from src.policy import compile_policy

SOURCE = (
    "Total refunds per order must not exceed $300, including all paid refunds, "
    "all pending refunds and this request.\n"
    "If total refunds for an order would exceed $100.00, require one-time human "
    "approval for that exact refund within the last 5 minutes.\n"
    "Agents may refund only to the original payment method."
)
POLICY = compile_policy(SOURCE)
FARE = request("fare", 21_000)
BACK = request("back", 4500)


@pytest.mark.parametrize("approve", [False, True])
def test_only_operator_can_release_the_current_reservation(approve):
    with closing(Gateway(POLICY)) as gateway:
        desk = gateway.port("west")
        held = desk.call(FARE)
        assert not hasattr(desk, "cancel")
        assert desk.call(FARE | {"tool": "cancel"})["failed"] == ["INPUT"]
        with pytest.raises(ValueError):
            gateway.cancel(held["hash"][:12])
        target = gateway.approve(held["hash"]) if approve else desk.call(FARE)
        for stale in (held["hash"], "0" * 64):
            denied = gateway.cancel(stale)
            assert (denied["decision"], denied["failed"]) == ("deny", ["NOT_OPEN"])

        other = gateway.call("east", request("other", 9000))
        assert other["failed"] == ["REVIEW"] and other["pending_cents"] == 21_000
        extra = request("extra", 1000)
        assert desk.call(extra)["failed"] == ["CAP", "REVIEW"]
        event = gateway.cancel(target["hash"], label="Passenger withdrew")
        assert event["action"] == event["decision"] == "cancel"
        assert event["failed"] == [] and event["ref"] == target["hash"]
        assert event["request_id"] == "fare" and event["label"] == "Passenger withdrew"
        assert event["before_cents"] == event["after_cents"] == 0
        assert gateway.cancel(target["hash"])["failed"] == ["NOT_OPEN"]
        assert gateway.approve(target["hash"])["failed"] == ["PENDING"]
        for retry in (FARE, request("fare", 1)):
            denied = desk.call(retry)
            assert denied["failed"] == ["CANCELLED"] and denied["ref"] == event["hash"]
        paid = desk.call(extra)
        assert paid["decision"] == "allow" and paid["pending_cents"] == 9000
        bundle = gateway.export()
    assert [p["request_id"] for p in bundle["payments"]] == ["extra"]
    assert replay_export(bundle) == paid["hash"]


def test_new_review_supersedes_expired_grant_and_clears_both_on_cancel():
    now = 0
    with closing(Gateway(POLICY, clock=lambda: now)) as gateway:
        grant = gateway.approve(gateway.call("west", FARE)["hash"])
        now = 300
        renewed = gateway.call("west", FARE)
        assert renewed["failed"] == ["REVIEW"]
        assert gateway.cancel(grant["hash"])["failed"] == ["NOT_OPEN"]
        assert gateway.cancel(renewed["hash"])["decision"] == "cancel"
        assert gateway.call("west", FARE)["failed"] == ["CANCELLED"]
        assert gateway.call("east", request("fresh", 10_000))["pending_cents"] == 0
        replay_export(gateway.export())


def test_payment_is_final_and_replay_rejects_a_rehashed_cancellation():
    with closing(Gateway(POLICY)) as gateway:
        grant = gateway.approve(gateway.call("west", FARE)["hash"])
        assert gateway.call("west", FARE)["decision"] == "allow"
        assert gateway.cancel(grant["hash"])["failed"] == ["NOT_OPEN"]
        bundle = gateway.export()
    assert replay_export(bundle) == bundle["head"]
    event = bundle["events"][-1]
    event.update(decision="cancel", failed=[])
    del event["hash"]
    bundle["head"] = event["hash"] = digest(event)
    with pytest.raises(ValueError, match="Replay diverged"):
        replay_export(bundle)


@pytest.mark.parametrize("approve", [False, True])
def test_two_writers_serialize_cancellation_and_retry(tmp_path, approve):
    path = tmp_path / "refunds.sqlite"
    with closing(Gateway(POLICY, path, clock=lambda: 0)) as gateway:
        target = gateway.call("west", FARE)
        if approve:
            target = gateway.approve(target["hash"])
    ready = Barrier(2, timeout=10)

    def write(action):
        with closing(Gateway(POLICY, path, clock=lambda: 0)) as writer:
            ready.wait()
            if action == "cancel":
                return writer.cancel(target["hash"])
            return writer.call("west", FARE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        cancel, retry = pool.map(write, ("cancel", "retry"))
    if cancel["seq"] < retry["seq"]:
        assert cancel["decision"] == "cancel" and retry["failed"] == ["CANCELLED"]
    else:
        assert cancel["failed"] == ["NOT_OPEN"]
        assert (retry["decision"], retry["failed"]) == (
            ("allow", []) if approve else ("deny", ["REVIEW"])
        )
    with closing(Gateway(POLICY, path)) as reopened:
        bundle = reopened.export()
    assert bundle["events"][-2:] == sorted((cancel, retry), key=lambda event: event["seq"])
    assert len(bundle["payments"]) == int(retry["decision"] == "allow")
    assert replay_export(bundle) == bundle["head"]


@pytest.fixture
def protected(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    from src import protection

    now = [1000]
    monkeypatch.setattr(protection, "time", lambda: now[0])
    folder, key = tmp_path / "ledger", tmp_path / "operator.key"
    protection.initialize(folder, key, policy=SOURCE)
    profile = protection.load_profile(folder / "profile.json")

    def sign(event, *, cancel=False):
        return protection.sign(event, event["hash"], key, cancel=cancel)

    with closing(Gateway(**profile, clock=lambda: now[0])) as gateway:
        gateway.call("west", request("out", 6000))
        yield gateway, sign, now


def test_protected_cancellation_requires_its_own_signature_and_frees_the_booking(protected):
    gateway, sign, _ = protected
    held = gateway.call("east", BACK)
    ref = held["hash"]
    cancel = sign(held, cancel=True)
    before = gateway.export()
    for proof in (None, sign(held)):
        with pytest.raises(ValueError):
            gateway.cancel(ref, proof=proof)
    with pytest.raises(ValueError):
        gateway.approve(ref, proof=cancel)
    assert gateway.export() == before
    assert gateway.cancel(ref, proof=cancel)["decision"] == "cancel"
    replacement = gateway.call("east", BACK | {"request_id": "new"})
    assert replacement["failed"] == ["REVIEW"] and replacement["pending_cents"] == 0
    grant = gateway.approve(replacement["hash"], proof=sign(replacement))
    assert gateway.cancel(grant["hash"], proof=sign(grant, cancel=True))["decision"] == "cancel"
    bundle = gateway.export()
    assert bundle["payments"] == before["payments"]
    assert replay_export(bundle) == bundle["head"]


def test_replacing_a_renewed_hold_cannot_reactivate_an_old_approval_hash(protected):
    gateway, sign, now = protected
    held = gateway.call("east", BACK)
    grant = gateway.approve(held["hash"], proof=sign(held))
    now[0] += 300
    renewed = gateway.call("east", BACK)
    assert renewed["failed"] == ["REVIEW"]
    now[0] += 300
    extra = request("extra", 1000)
    other = gateway.call("east", extra)
    assert other["failed"] == ["REVIEW"] and other["pending_cents"] == 4500

    for stale in (held, grant):
        denied = gateway.cancel(stale["hash"], proof=sign(stale, cancel=True))
        assert denied["failed"] == ["NOT_OPEN"]
    cancelled = gateway.cancel(renewed["hash"], proof=sign(renewed, cancel=True))
    assert cancelled["decision"] == "cancel" and cancelled["ref"] == renewed["hash"]
    assert gateway.call("east", BACK)["failed"] == ["CANCELLED"]
    assert gateway.approve(other["hash"], proof=sign(other))["decision"] == "approve"
    paid = gateway.call("east", extra)
    assert paid["after_cents"] == 7000 and paid["pending_cents"] == 0
    assert replay_export(gateway.export()) == paid["hash"]
