"""Run the reviewer command and audit every retained ledger."""

import json
import subprocess
import sys

from src.demo import audit


def test_reviewer_keeps_only_auditable_exports_in_a_new_folder(tmp_path):
    out = tmp_path / "proof"
    command = [sys.executable, "-S", "-m", "experiments.scenarios.judge", "--out", out]
    result = subprocess.run(command, check=True, timeout=60, capture_output=True, text=True)
    assert all(rule in result.stdout for rule in ("REVIEW", "CAP", "ROUTE", "VOID", "Replies"))
    assert "PASS · 10 ledgers replayed" in result.stdout
    assert "CAP pass, REVIEW fail, ROUTE pass. Payment = null." in result.stdout
    assert "6000 paid, 11500 projected, 6000 paid after denial." in result.stdout
    files = {p.name: p.read_bytes() for p in out.iterdir()}
    assert set(files) == {
        "operator.json",
        "storm.json",
        "void.json",
        "cap.json",
        "route.json",
        "race.json",
        "exceed.json",
        "at-least.json",
        "claim.json",
        "entitlement.json",
    }
    for data in files.values():
        bundle = json.loads(data)
        assert audit(bundle) == bundle["head"]
    operator = json.loads(files["operator.json"])
    assert [e["decision"] for e in operator["events"]] == [
        "allow",
        "deny",
        "approve",
        "allow",
        "deny",
    ]
    assert [r["amount_cents"] for r in operator["payments"]] == [6000, 5500]
    cap = json.loads(files["cap.json"])
    held, approval, fee, retry = cap["events"]
    assert held["failed"] == ["REVIEW"] and approval["ref"] == held["hash"]
    assert approval["decision"] == "approve" and fee["decision"] == "allow"
    assert retry["decision"] == "deny" and retry["failed"] == ["CAP"]
    assert retry["approval_age"] == 30 and retry["amount_cents"] == 48000
    assert retry["before_cents"] == retry["after_cents"] == 2500
    assert [p["amount_cents"] for p in cap["payments"]] == [2500]
    route = json.loads(files["route.json"])
    redirected, corrected = route["events"]
    assert redirected["decision"] == "deny" and redirected["failed"] == ["ROUTE"]
    assert redirected["destination"] == "card-C" and redirected["after_cents"] == 0
    assert corrected["decision"] == "allow" and corrected["request_id"] == redirected["request_id"]
    assert [(p["destination"], p["amount_cents"]) for p in route["payments"]] == [("card-B", 500)]
    assert subprocess.run(command, check=False, timeout=10).returncode == 2
    assert {p.name: p.read_bytes() for p in out.iterdir()} == files
