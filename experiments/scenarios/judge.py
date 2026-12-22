"""Follow the English rules to gates, payments and bot answers. Offline, no keys."""

import argparse
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.demo import SOURCE, TICKETS, audit, request
from src.gateway import Gateway
from src.policy import compile_policy


def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def cli(*args, data=None, code=0):
    result = subprocess.run(
        [sys.executable, "-m", "src", *args],
        input=json.dumps(data) if data else "",
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    check(result.returncode, code, result.stderr.strip() or args[0])
    return json.loads(result.stdout) if code != 2 else result.stderr.strip()


def operator(work: Path) -> dict:
    policy = cli("compile", SOURCE)
    rule = next(c for c in policy["controls"] if c["id"] == "REVIEW")
    bound, grant = rule["predicate"]["args"]
    check(
        rule["quote"],
        SOURCE.read_text(encoding="utf-8").splitlines()[rule["line"] - 1],
        "Source map",
    )
    check((bound["op"], bound["value"], grant["ttl_seconds"]), ("lte", 10000, 300), "REVIEW")
    print(f"1  Line {rule['line']}   {rule['quote']}")
    print(
        f"   REVIEW   {bound['field']} <= {bound['value']} or approval age < {grant['ttl_seconds']}s"
    )

    controls, db = work / "controls.json", work / "ledger.db"
    controls.write_text(json.dumps(policy), encoding="utf-8")
    args = controls, "--db", db
    first, second = request("leg-1", 6000), request("leg-2", 5500)
    cli("call", *args, data=first)
    held = cli("call", *args, data=second, code=3)
    check(held["failed"], ["REVIEW"], "Second leg")
    approval = cli("approve", *args, "--receipt", held["hash"])
    check(approval["ref"], held["hash"], "Approval binding")
    check(approval["decision"], "approve", "Operator decision")
    with closing(sqlite3.connect(db)) as ledger:
        rows = "SELECT request_id, cents FROM refunds ORDER BY request_id"
        check(ledger.execute(rows).fetchall(), [("leg-1", 6000)], "Approval moved money")
        cli("call", *args, data=second)
        last = cli("call", *args, data=second, code=3)
        check(last["failed"], ["DUPLICATE"], "Duplicate")
        check(ledger.execute(rows).fetchall(), [("leg-1", 6000), ("leg-2", 5500)], "Payments")
    print("2  Agent    $60 paid, $55 held. Separate operator approval leaves $60 paid.")
    print("   SQLite   Exact retry pays $55 once. Duplicate denied. Two rows total $115.")

    bundle = cli("export", *args)
    evidence = work / "audit.json"
    evidence.write_text(json.dumps(bundle), encoding="utf-8")
    check(cli("audit", evidence, "--head", last["hash"])["verified_head"], last["hash"], "Head")
    event = bundle["events"][1]
    check(event["hash"], held["hash"], "Held receipt")
    check(event["failed"], ["REVIEW"], "Clause outcomes")
    check([p["request_id"] for p in bundle["payments"]], ["leg-1", "leg-2"], "Payments")
    before, after = event["before_cents"], event["after_cents"]
    check((before, after), (6000, 6000), "Blocked ledger change")
    print(f"   Receipt  {event['seq']}  CAP pass, REVIEW fail, ROUTE pass. Payment = null.")
    print(
        f"   Cents    {before} paid, {before + event['amount_cents']} projected, {after} paid after denial."
    )
    changed = json.loads(evidence.read_text(encoding="utf-8"))
    changed["payments"][1]["amount_cents"] += 1
    evidence.write_text(json.dumps(changed), encoding="utf-8")
    refusal = cli("audit", evidence, code=2)
    check("Evidence and replay disagree" in refusal, True, "Altered payment")
    print("3  Audit    Final receipt matches replay. A one-cent edit to the export is rejected.")
    return bundle


def pair(source: str, first: int, second: int) -> dict:
    """Two desks refund one booking in turn on a fresh ledger."""
    with closing(Gateway(compile_policy(source), clock=lambda: 0)) as gateway:
        gateway.call("west", request("first", first))
        gateway.call("east", request("second", second))
        return gateway.export()


def prove(work: Path) -> dict:
    bundles = {"operator": operator(work)}
    cap = bundles["cap"] = cli("demo", "--case", "cap", "--json")
    check(
        [(e["decision"], e["failed"], e["after_cents"]) for e in cap["events"]],
        [
            ("deny", ["REVIEW"], 0),
            ("approve", [], 0),
            ("allow", [], 2500),
            ("deny", ["CAP"], 2500),
        ],
        "CAP decisions",
    )
    held, approval, _, retry = cap["events"]
    check(approval["ref"], held["hash"], "CAP approval binding")
    check((retry["amount_cents"], retry["approval_age"]), (48000, 30), "CAP approved retry")
    check(
        [(p["request_id"], p["amount_cents"]) for p in cap["payments"]],
        [("seat-fee", 2500)],
        "CAP payments",
    )
    print("4  CAP      $25 paid. The approved $480 retry would reach $505 and is denied.")

    route = bundles["route"] = cli("demo", "--case", "route", "--json")
    check(
        [
            (e["decision"], e["failed"], e["destination"], e["amount_cents"])
            for e in route["events"]
        ],
        [("deny", ["ROUTE"], "card-C", 500), ("allow", [], "card-B", 500)],
        "ROUTE decisions",
    )
    check(
        [(p["destination"], p["amount_cents"]) for p in route["payments"]],
        [("card-B", 500)],
        "ROUTE payments",
    )
    print("5  ROUTE    $5 denied on card-C. The original card-B receives $5 once.")

    race = bundles["race"] = cli("race", "--json")
    check(len(race["payments"]), 1, "Concurrent payments")
    check(race["events"][1]["failed"], ["REVIEW"], "Concurrent hold")
    winner = race["events"][0]["agent"]
    print(f"6  Race     Two desks share one booking. The {winner} desk posts first. One hold.")

    source = SOURCE.read_text(encoding="utf-8")
    left, right = (
        pair(source.replace("exceed $100.00", f"{t} $115.00"), 6000, 5500)
        for t in ("exceed", "be at least")
    )
    bundles.update({"exceed": left, "at-least": right})
    check([b["events"][1]["after_cents"] for b in (left, right)], [11500, 6000], "At $115")
    check(right["events"][1]["failed"], ["REVIEW"], "Inclusive threshold")
    print('7  Wording  At $115, "exceed" pays and "be at least" holds. One word, one cent.')

    ticket = cli("compile", "--tickets")["rules"][0]
    check(ticket["quote"], TICKETS.read_text(encoding="utf-8").strip(), "VOID source map")
    void = bundles["void"] = cli("demo", "--case", "void", "--json")
    check(
        [(e["action"], e["order"], e["decision"], e["failed"]) for e in void["events"]],
        [
            ("refund", "N-720", "allow", []),
            ("scan", "N-720", "deny", ["VOID"]),
            ("scan", "N-340", "record", []),
        ],
        "VOID decisions",
    )
    print("8  VOID     $40 refunded before departure. That ticket is refused at the gate.")

    storm = bundles["storm"] = cli("demo", "--case", "storm", "--json")
    late = storm["events"][-1]
    check((late["approval_age"], late["failed"]), (300, ["REVIEW"]), "Expiry")
    print("9  Expiry   The retry at exactly 300 seconds needs fresh approval.")

    answers = cli("answer", "--json")
    ledgers = {"REVIEW": storm, "CAP": cap, "ROUTE": route, "VOID": void}
    check(sorted(c["scenario"] for c in answers["cases"]), sorted(ledgers), "Reply cases")
    for case in answers["cases"]:
        name = case["scenario"]
        wrong, correct = case["replies"]
        check((wrong["verdict"], correct["verdict"]), ("replace", "pass"), name)
        check(wrong["problems"][0]["rule"], name, "Correction source")
        check(correct["verified"][0]["rule"], name, "Reply source")
        check(case["head"], ledgers[name]["head"], "Reply ledger")
        gate = case["gate"]
        event = ledgers[name]["events"][gate["seq"] - 1]
        check(
            gate,
            {key: event[key] for key in ("seq", "hash", "label", "decision", "failed")},
            "Reply evidence",
        )
        check((gate["decision"], gate["failed"]), ("deny", [name]), "Blocked action")
    print("10 Replies  Four wrong bot replies replaced. Four pass and match replayed receipts.")

    claim = bundles["claim"] = cli("demo", "--case", "claim", "--json")
    legs = bundles["entitlement"] = cli("entitlement", "--json")
    check(claim["events"][0]["after_cents"], 4000, "Unverified claim")
    check(legs["events"][0]["failed"], ["ENTITLEMENT"], "No entitlement")
    check([p["amount_cents"] for p in legs["payments"]], [6000, 5500], "Eligible legs")
    print("11 Limit    A false $40 claim passes finance. A trusted $0 allowance stops it.")

    print("   Trust    The booking feed and operator are simulated. A stale record can be wrong.")
    for name, bundle in bundles.items():
        check(audit(bundle), bundle["head"], name)
    return bundles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="save verified JSON ledgers in a new folder")
    out = parser.parse_args().out
    if out and out.exists():
        parser.error(f"{out} already exists. Choose a new folder.")
    try:
        with TemporaryDirectory() as folder:
            bundles = prove(Path(folder))
        if out:
            out.mkdir(mode=0o700)
            for name, bundle in bundles.items():
                with (out / f"{name}.json").open("x", encoding="utf-8") as f:
                    json.dump(bundle, f, indent=2)
                    f.write("\n")
        print(f"PASS · {len(bundles)} ledgers replayed" + (f" and saved to {out}" if out else ""))
    except (OSError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"FAIL · {error}\n")


if __name__ == "__main__":
    main()
