"""Turn the compiled limits into boundary cases. Check both predicates and dispatch."""

from contextlib import closing
from pathlib import Path

from .demo import request
from .gateway import ORDERS, Gateway, replay_export
from .io_utils import canonical
from .policy import PENDING_PROJECTION, evaluate, limits, load_artifact


def verify(artifact: dict, *, out: Path | None = None, include_ledgers: bool = False) -> dict:
    """Replay on fresh ledgers. The workbench keeps evidence in memory only."""
    artifact = load_artifact(artifact)
    cap, free, ttl = limits(artifact)
    checks = []
    for name, total, original, age, failed in (
        ("at cap", cap, True, 0, []),
        ("one cent over cap", cap + 1, True, 0, ["CAP"]),
        ("unreviewed limit", free, True, None, []),
        ("one cent over limit", free + 1, True, None, ["REVIEW"]),
        ("last valid second", free + 1, True, ttl - 1, []),
        ("expired", free + 1, True, ttl, ["REVIEW"]),
        ("original route", 1, True, None, []),
        ("redirected", 1, False, None, ["ROUTE"]),
    ):
        facts = {"projected_cents": total, "original": original, "approval_age": age}
        if evaluate(artifact, **facts) != failed:
            raise ValueError(f"Predicate mismatch for {name}")
        checks.append({"case": name, **facts, "failed": failed})

    # A large custom cap should not silently skip enforcement just because the
    # example bookings are small. Keep the actual booking register in each export.
    order = max(ORDERS, key=lambda key: ORDERS[key][0])
    paid, card = ORDERS[order]
    orders = None
    if cap >= paid:
        order, paid = "N-901", min(cap + 1, 99_999_999)
        orders = {**ORDERS, order: (paid, card)}
    runs = {}
    exports = {}
    unreachable = []

    def expect(event, decision, failed=()):
        if event["decision"] != decision or event["failed"] != list(failed):
            raise ValueError(f"Unexpected enforcement result: {event}")

    def record(name, gateway, filename):
        bundle = gateway.export()
        replay_export(bundle)
        runs[name] = {
            "outcomes": [e["decision"] for e in bundle["events"]],
            "failed": [e["failed"] for e in bundle["events"]],
            "payments": len(bundle["payments"]),
            "paid_cents": sum(p["amount_cents"] for p in bundle["payments"]),
            "head": bundle["head"],
        }
        if out is not None:
            runs[name]["file"] = filename
        if out is not None or include_ledgers:
            exports[filename] = bundle

    now = 0

    def ledger():
        return closing(Gateway(artifact, orders=orders, clock=lambda: now))

    with ledger() as gateway:
        expect(gateway.call("a", request("bad", 1, order, "card-A")), "deny", ["ROUTE"])
        expect(gateway.call("a", request("good", 1, order, card)), "allow")
        record("route", gateway, "route.json")

    for age in (ttl - 1, ttl):
        with ledger() as gateway:
            expect(gateway.call("a", request("first", free, order, card)), "allow")
            extra = request("second", 1, order, card)
            held = gateway.call("b", extra)
            expect(held, "deny", ["REVIEW"])
            expect(gateway.approve(held["hash"]), "approve")
            now += age
            if age < ttl:
                expect(gateway.call("b", extra), "allow")
                expect(gateway.call("b", extra), "deny", ["DUPLICATE"])
            else:
                expect(gateway.call("b", extra), "deny", ["REVIEW"])
            record(f"split + {age}s", gateway, "fresh.json" if age < ttl else "expired.json")

    reserves = artifact.get("projection") == PENDING_PROJECTION
    if reserves:
        with ledger() as gateway:
            first = request("held", free + 1, order, card)
            held = gateway.call("a", first)
            expect(held, "deny", ["REVIEW"])
            other = gateway.call("b", request("other", 1, order, card))
            blocked = ["CAP"] if free + 2 > cap else []
            blocked.append("REVIEW")
            if free + 2 > paid:
                blocked.append("BALANCE")
            expect(other, "deny", blocked)
            expect(gateway.approve(held["hash"]), "approve")
            settled = gateway.call("a", first)
            expect(settled, "allow")
            if other.get("pending_cents") != free + 1 or settled["after_cents"] != free + 1:
                raise ValueError("Pending refunds must be counted once and paid separately")
            record("pending refunds", gateway, "pending.json")

    for concurrent in (0, 1):
        with ledger() as gateway:
            exact = request("cap", cap, order, card)
            held = gateway.call("a", exact)
            expect(held, "deny", ["REVIEW"])
            expect(gateway.approve(held["hash"]), "approve")
            if concurrent:
                # A second desk acts between review and dispatch. Recheck the hard cap.
                failed = ["CAP"]
                if reserves:
                    failed.append("REVIEW")
                if cap == paid:
                    failed.append("BALANCE")
                    unreachable.append("CAP alone cannot fail above the maximum booking balance")
                other = gateway.call("b", request("other", 1, order, card))
                if reserves:
                    expect(other, "deny", failed)
                    expect(gateway.call("a", exact), "allow")
                else:
                    expect(other, "allow")
                    expect(gateway.call("a", exact), "deny", failed)
            else:
                expect(gateway.call("a", exact), "allow")
            record(
                f"approved cap + {concurrent}c",
                gateway,
                "over-cap.json" if concurrent else "cap.json",
            )
    if out is not None:
        out.mkdir(mode=0o700)
        for filename, bundle in exports.items():
            with (out / filename).open("x", encoding="utf-8", newline="\n") as f:
                f.write(canonical(bundle) + "\n")
    report = {
        "digest": artifact["digest"],
        "booking": {"order": order, "balance_cents": paid},
        "checks": checks,
        "replayed": runs,
        "unreachable_in_ledger": unreachable,
    }
    if include_ledgers:
        report["limits"] = {
            **({"projection": PENDING_PROJECTION} if reserves else {}),
            "cap_cents": cap,
            "review_from_cents": free + 1,
            "expires_at_second": ttl,
        }
        report["ledgers"] = {
            name.removesuffix(".json").replace("-", "_"): bundle for name, bundle in exports.items()
        }
    return report
