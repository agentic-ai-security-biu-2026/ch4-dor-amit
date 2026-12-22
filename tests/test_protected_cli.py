"""Exercise separate agent, reviewer and auditor processes on disposable ledgers."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from src.demo import SOURCE

pytest.importorskip("cryptography")

OUTBOUND = {
    "tool": "refund",
    "order": "N-720",
    "request_id": "leg-1",
    "amount_cents": 6000,
    "destination": "card-A",
}
RETURN = dict(OUTBOUND, request_id="leg-2", amount_cents=5500)


def cli(*args, data=None, code=0):
    result = subprocess.run(
        [sys.executable, "-m", "src", *args],
        input=json.dumps(data) if data is not None else "",
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == code, result.stderr
    if code == 2:
        assert not result.stdout and result.stderr and "Traceback" not in result.stderr
        return
    return json.loads(result.stdout)


@pytest.fixture
def ledger(tmp_path):
    directory, key = tmp_path / "rail ledger", tmp_path / "operator.key"
    created = cli("init", "--protected", directory, "--key", key)
    assert cli("export", "--protected", directory)["head"] == created["root"]
    return directory, key


@pytest.fixture
def review(ledger, tmp_path):
    directory, _ = ledger
    args = "call", "--protected", directory, "--desk"
    assert cli(*args, "west", data=OUTBOUND)["after_cents"] == 6000
    held = cli(*args, "east", data=RETURN, code=3)
    assert held["failed"] == ["REVIEW"] and held["after_cents"] == 6000
    hold = tmp_path / "hold.json"
    hold.write_text(json.dumps(held))
    return hold, held["hash"]


def test_signed_cancellation_retires_the_unpaid_request_across_processes(ledger, review, tmp_path):
    directory, key = ledger
    hold, receipt = review
    shared = "--protected", directory
    cancel = "cancel", *shared, "--receipt", receipt
    signature = tmp_path / "cancel.json"
    cli(*cancel, code=2)
    proof = cli("sign", "--cancel", hold, "--receipt", receipt, "--key", key)
    signature.write_text(json.dumps(proof))
    cli("approve", *shared, "--receipt", receipt, "--proof", signature, code=2)
    event = cli(*cancel, "--proof", signature)
    assert event["decision"] == "cancel" and event["after_cents"] == 6000
    retry = cli("call", *shared, "--desk", "east", data=RETURN, code=3)
    assert retry["failed"] == ["CANCELLED"] and retry["ref"] == event["hash"]
    bundle = cli("export", *shared)
    assert [p["request_id"] for p in bundle["payments"]] == ["leg-1"]
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(bundle))
    report = cli(
        "audit",
        evidence,
        "--profile",
        directory / "profile.json",
        "--head",
        retry["hash"],
    )
    assert report["verified_head"] == retry["hash"]


@pytest.mark.parametrize(
    "option, source",
    [
        ("--policy", ""),
        ("--policy", "Approve large refunds."),
    ],
)
def test_invalid_policy_leaves_no_key_or_ledger(tmp_path, option, source):
    directory, key = tmp_path / "ledger", tmp_path / "operator.key"
    path = tmp_path / "rules.txt"
    path.write_text(source, encoding="utf-8")
    cli("init", "--protected", directory, "--key", key, option, path, code=2)
    assert not directory.exists() and not key.exists()


@pytest.mark.parametrize("condition, failures", [("exceed", []), ("be at least", ["REVIEW"])])
def test_custom_policies_stay_pinned_across_processes(tmp_path, condition, failures):
    directory, key = tmp_path / "ledger", tmp_path / "operator.key"
    policy = tmp_path / "finance.txt"
    source = SOURCE.read_text(encoding="utf-8").replace("exceed $100.00", f"{condition} $57.50")
    policy.write_text(source, encoding="utf-8", newline="\n")
    args = "--protected", directory
    cli("init", *args, "--key", key, "--policy", policy)
    policy.unlink()

    west = "call", *args, "--desk", "west"
    redirect = dict(OUTBOUND, amount_cents=500, destination="card-B")
    assert cli(*west, data=redirect, code=3)["failed"] == ["ROUTE"]
    assert cli(*west, data=dict(OUTBOUND, amount_cents=3000))["after_cents"] == 3000
    east = "call", *args, "--desk", "east"
    result = cli(*east, data=dict(RETURN, amount_cents=2750), code=3 if failures else 0)
    assert result["failed"] == failures
    bundle = cli("export", *args)
    assert bundle["artifact"]["source"] == source
    paid = [p["amount_cents"] for p in bundle["payments"]]
    assert paid == ([3000] if failures else [3000, 2750])


@pytest.mark.parametrize("cap, failures", [("$114.99", ["CAP"]), ("$115.00", [])])
def test_signed_retry_rechecks_custom_cap_after_an_intervening_cent(tmp_path, cap, failures):
    directory, key = tmp_path / "ledger", tmp_path / "operator.key"
    policy = tmp_path / "finance.txt"
    policy.write_text(SOURCE.read_text(encoding="utf-8").replace("$500.00", cap), encoding="utf-8")
    args = "--protected", directory
    cli("init", *args, "--key", key, "--policy", policy)
    public = tmp_path / "trusted.json"
    public.write_bytes((directory / "profile.json").read_bytes())
    cli("call", *args, "--desk", "west", data=OUTBOUND)
    east = "call", *args, "--desk", "east"
    fare = dict(RETURN, amount_cents=5499)
    held = cli(*east, data=fare, code=3)
    assert held["failed"] == ["REVIEW"]
    hold, proof = tmp_path / "hold.json", tmp_path / "proof.json"
    hold.write_text(json.dumps(held))
    ref = "--receipt", held["hash"]
    proof.write_text(json.dumps(cli("sign", hold, *ref, "--key", key)))
    approved = cli("approve", *args, *ref, "--proof", proof)
    assert approved["after_cents"] == 6000

    cli(*east, data=dict(RETURN, request_id="fee", amount_cents=1))
    result = cli(*east, data=fare, code=3 if failures else 0)
    assert result["failed"] == failures and result["ref"] == approved["hash"]
    assert result["before_cents"] == 6001
    with closing(sqlite3.connect(directory / "refunds.sqlite")) as db:
        totals = db.execute("SELECT count(*), sum(cents) FROM refunds").fetchone()
        assert totals == ((2, 6001) if failures else (3, 11500))
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(cli("export", *args)))
    cli("audit", evidence, "--profile", public, "--head", result["hash"])


def test_signed_review_pays_once_and_audits_with_only_public_material(ledger, review, tmp_path):
    directory, key = ledger
    hold, receipt = review
    public = tmp_path / "trusted.json"
    public.write_bytes((directory / "profile.json").read_bytes())
    signed = cli("sign", hold, "--receipt", receipt, "--key", key)
    assert set(signed) == {"issued", "signature"}
    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps(signed))
    key.unlink()  # Neither the gateway nor the auditor needs access to the operator's key.

    args = "--protected", directory
    approval = cli("approve", *args, "--receipt", receipt, "--proof", proof)
    assert approval["decision"] == "approve" and approval["ref"] == receipt
    assert approval["proof"] == signed and approval["after_cents"] == 6000
    retry = "call", *args, "--desk", "east"
    assert cli(*retry, data=RETURN)["after_cents"] == 11500
    last = cli(*retry, data=RETURN, code=3)
    assert last["failed"] == ["DUPLICATE"]
    with closing(sqlite3.connect(directory / "refunds.sqlite")) as db:
        assert db.execute(
            "SELECT request_id, cents FROM refunds ORDER BY request_id"
        ).fetchall() == [
            ("leg-1", 6000),
            ("leg-2", 5500),
        ]

    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(cli("export", *args)))
    audit = "audit", evidence, "--head", last["hash"]
    cli(*audit, code=2)
    cli("audit", evidence, "--profile", public, "--head", receipt, code=2)
    assert cli(*audit, "--profile", public) == {"verified_head": last["hash"]}
    altered = json.loads(public.read_bytes())
    altered["protection"]["expires"] += 1
    public.write_text(json.dumps(altered))
    cli(*audit, "--profile", public, code=2)


def test_unsigned_and_wrong_key_approvals_leave_review_pending(ledger, review, tmp_path):
    directory, key = ledger
    hold, receipt = review
    approve = "approve", "--protected", directory, "--receipt", receipt
    cli(*approve, code=2)
    cli("approve", "--db", directory / "refunds.sqlite", "--receipt", receipt, code=2)
    other = tmp_path / "other.key"
    cli("init", "--protected", tmp_path / "other", "--key", other)
    proof = tmp_path / "wrong.json"
    proof.write_text(json.dumps(cli("sign", hold, "--key", other, "--receipt", receipt)))
    cli(*approve, "--proof", proof, code=2)
    assert cli("export", "--protected", directory)["head"] == receipt
    proof.write_text(json.dumps(cli("sign", hold, "--key", key, "--receipt", receipt)))
    assert cli(*approve, "--proof", proof)["decision"] == "approve"


def test_sign_requires_the_exact_reviewed_document(ledger, review):
    _, key = ledger
    hold, receipt = review
    cli("sign", hold, "--receipt", "0" * 64, "--key", key, code=2)
    altered = json.loads(hold.read_bytes())
    altered["amount_cents"] -= 1
    hold.write_text(json.dumps(altered))
    cli("sign", hold, "--receipt", receipt, "--key", key, code=2)


def test_key_is_separate_and_never_overwritten(ledger, tmp_path):
    directory, key = ledger
    hidden = tmp_path / "unsafe"
    cli("init", "--protected", hidden, "--key", hidden / "operator.key", code=2)
    assert not (hidden / "operator.key").exists()
    original = key.read_bytes()
    cli("init", "--protected", tmp_path / "other", "--key", key, code=2)
    assert not (tmp_path / "other").exists()
    assert key.read_bytes() == original
    assert original.hex() not in (directory / "profile.json").read_text()


@pytest.mark.skipif(os.name != "posix", reason="POSIX key permissions")
def test_sign_rejects_shared_key_file(ledger, review):
    directory, key = ledger
    hold, receipt = review
    assert directory.stat().st_mode & 0o077 == 0
    assert key.stat().st_mode & 0o077 == 0
    key.chmod(0o640)
    cli("sign", hold, "--receipt", receipt, "--key", key, code=2)


def test_desk_identity_cannot_come_from_stdin(ledger):
    directory, _ = ledger
    args = "call", "--protected", directory
    cli(*args, data=OUTBOUND, code=2)
    for data in ({**OUTBOUND, "agent": "west"}, {**OUTBOUND, "leg": "outbound"}):
        denied = cli(*args, "--desk", "east", data=data, code=3)
        assert denied["failed"] == ["INPUT"] and denied["after_cents"] == 0
    assert cli(*args, "--desk", "west", data=OUTBOUND)["decision"] == "allow"


def test_protected_calls_never_recreate_missing_ledger_or_drop_scope(ledger):
    directory, _ = ledger
    profile, db = directory / "profile.json", directory / "refunds.sqlite"
    args = "call", "--protected", directory, "--desk", "west"
    original = profile.read_bytes()
    altered = json.loads(original)
    altered["protection"]["expires"] += 1
    profile.write_text(json.dumps(altered))
    cli(*args, data=OUTBOUND, code=2)
    del altered["protection"]
    profile.write_text(json.dumps(altered))
    cli(*args, data=OUTBOUND, code=2)
    profile.unlink()
    cli(*args, data=OUTBOUND, code=2)
    profile.write_bytes(original)
    assert cli("export", "--protected", directory)["events"] == []
    db.unlink()
    cli(*args, data=OUTBOUND, code=2)
    assert not db.exists()
    db.touch()
    cli(*args, data=OUTBOUND, code=2)
    assert db.stat().st_size == 0
