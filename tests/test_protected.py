"""Signed supervisor approvals with a separate signing key and a pinned validity window."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from threading import Barrier

import pytest

from src.demo import audit, request
from src.gateway import Gateway
from src.io_utils import digest

pytest.importorskip("cryptography")
from src import protection

OUT = request("leg-1", 6000)
BACK = request("leg-2", 5500)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    now = [1000]
    monkeypatch.setattr(protection, "time", lambda: now[0])
    folder, key = tmp_path / "ledger", tmp_path / "operator.key"
    protection.initialize(folder, key)
    profile = protection.load_profile(folder / "profile.json")
    return profile, key, now


def open_book(setup):
    profile, key, now = setup
    return Gateway(
        **profile, path=key.parent / "ledger/refunds.sqlite", must_exist=True, clock=lambda: now[0]
    )


def hold(g):
    assert g.port("west").call(OUT)["decision"] == "allow"
    held = g.port("east").call(BACK)
    assert held["failed"] == ["REVIEW"]
    return held


def test_signatures_are_bound_to_ledger_receipt_and_issuance(setup):
    profile, key, now = setup
    with closing(open_book(setup)) as g:
        held = hold(g)
        ref = held["hash"]
        proof = protection.sign(held, ref, key)
        with pytest.raises(ValueError):
            protection.sign(held | {"amount_cents": 5501}, ref, key)
        other = deepcopy(profile)
        other["protection"]["ledger"] = "a" * 64
        with closing(Gateway(**other, clock=lambda: now[0])) as alt:
            same = hold(alt)
            assert same["hash"] != ref
            with pytest.raises(ValueError, match="signature"):
                alt.approve(same["hash"], proof=proof)
        now[0] += 1
        before = g.export()
        for invalid in (
            None,
            {},
            proof | {"issued": now[0]},
            proof | {"issued": True},
            proof | {"signature": "00" * 64},
            proof | {"extra": False},
        ):
            with pytest.raises(ValueError):
                g.approve(ref, proof=invalid)
            assert g.export() == before
        approval = g.approve(ref, proof=proof)
        assert approval["after_cents"] == 6000
        assert g.approve(ref, proof=proof)["failed"] == ["PENDING"]
        assert g.port("east").call(BACK | {"amount_cents": 5400})["failed"] == ["BINDING"]
        paid = g.port("east").call(BACK)
        assert paid["decision"] == "allow" and paid["ref"] == approval["hash"]
        assert g.port("east").call(BACK)["failed"] == ["DUPLICATE"]
        assert g.approve(ref, proof=proof)["failed"] == ["PENDING"]
        assert audit(g.export()) == g.export()["head"]


def test_audit_checks_signature_even_when_receipt_hash_is_recalculated(setup):
    _, key, _ = setup
    with closing(open_book(setup)) as g:
        held = hold(g)
        g.approve(held["hash"], proof=protection.sign(held, held["hash"], key))
        evidence = g.export()
        receipt = evidence["events"][-1]
        receipt["proof"]["signature"] = "11" * 64
        del receipt["hash"]
        evidence["head"] = receipt["hash"] = digest(receipt)
        with pytest.raises(ValueError, match="signature"):
            audit(evidence)


@pytest.mark.parametrize("age, expected", [(299, []), (300, ["REVIEW"])])
def test_approval_ttl_starts_at_signature_even_if_received_later(setup, age, expected):
    _, key, now = setup
    with closing(open_book(setup)) as g:
        held = hold(g)
        ref = held["hash"]
        proof = protection.sign(held, ref, key)
        now[0] += 45
        g.approve(ref, proof=proof)
    now[0] += age - 45
    with closing(open_book(setup)) as g:
        result = g.port("east").call(BACK)
        assert result["failed"] == expected and result["approval_age"] == age
        assert result["after_cents"] == (6000 if expected else 11500)
        audit(g.export())


def test_only_one_open_review_per_booking_and_recovery_after_timeout(setup):
    _, key, now = setup
    with closing(open_book(setup)) as g:
        held = hold(g)
        for i in range(12):
            raw = BACK if not i else BACK | {"request_id": str(i)}
            assert g.port("east").call(raw)["failed"] == ["REVIEW_OPEN"]
        now[0] += 300
        # Signing a stale hold now cannot renew it.
        ref = held["hash"]
        proof = protection.sign(held, ref, key)
        with pytest.raises(ValueError, match="signing window"):
            g.approve(ref, proof=proof)
        renewed = g.port("east").call(BACK)
        assert renewed["failed"] == ["REVIEW"]
        assert g.approve(ref, proof=proof)["failed"] == ["PENDING"]
        ref = renewed["hash"]
        g.approve(ref, proof=protection.sign(renewed, ref, key))
        assert g.port("east").call(BACK)["after_cents"] == 11500
        audit(g.export())


def test_snapshot_window_and_untrusted_fields(setup):
    _, _, now = setup
    with closing(open_book(setup)) as g:
        now[0] -= 1
        blocked = g.port("west").call(OUT)
        assert blocked["failed"] == ["SNAPSHOT"] and blocked["before_cents"] == 0
        now[0] += 1
        assert g.port("west").call(OUT)["decision"] == "allow"
        assert g.port("east").call(BACK | {"proof": {}})["failed"] == ["INPUT"]
        assert g.port("east").call(BACK)["failed"] == ["REVIEW"]
        audit(g.export())


@pytest.mark.parametrize("approve_first", [True, False])
def test_snapshot_expiry_cannot_be_overridden_by_a_fresh_signature(setup, approve_first):
    profile, key, now = setup
    now[0] = profile["protection"]["expires"] - 1
    with closing(open_book(setup)) as g:
        held = hold(g)
        proof = protection.sign(held, held["hash"], key)
        if approve_first:
            g.approve(held["hash"], proof=proof)
        now[0] += 1
        if not approve_first:
            with pytest.raises(ValueError):
                g.approve(held["hash"], proof=proof)
        assert g.port("east").call(BACK)["failed"] == ["SNAPSHOT"]
        assert g.db.execute("SELECT cents FROM refunds").fetchall() == [(6000,)]
        audit(g.export())


def test_concurrent_retries_after_rollback_spend_one_signed_approval(setup):
    _, key, _ = setup
    with closing(open_book(setup)) as g:
        held = hold(g)
        ref = held["hash"]
        g.approve(ref, proof=protection.sign(held, ref, key))
        before = g.export()
        g.db.execute("""CREATE TEMP TRIGGER stop BEFORE INSERT ON audit
                        BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(sqlite3.IntegrityError):
            g.port("east").call(BACK)
        assert g.export() == before
    sync = Barrier(4, timeout=10)

    def retry(_):
        with closing(open_book(setup)) as g:
            sync.wait()
            return g.port("east").call(BACK)["failed"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(retry, range(4))) == [
            [],
            ["DUPLICATE"],
            ["DUPLICATE"],
            ["DUPLICATE"],
        ]
    with closing(open_book(setup)) as g:
        assert g.db.execute("SELECT COUNT(*), sum(cents) FROM refunds").fetchone() == (2, 11500)
        audit(g.export())
