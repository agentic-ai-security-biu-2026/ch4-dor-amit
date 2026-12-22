"""Ledger parity check shared by the English compiler tests.

Each case states its intended limits separately. The gateway must make the same
decisions and SQLite payments as a short handwritten rule.
"""

from collections import Counter
from contextlib import closing

from src.demo import request
from src.gateway import ORDERS, Gateway, replay_export


def handwritten(intent, total, original, age):
    """The labels come from the experiment, never from the compiler's representation."""
    cap, free, ttl = intent
    failed = []
    if total > cap:
        failed.append("CAP")
    if total > free and (age is None or age < 0 or age >= ttl):
        failed.append("REVIEW")
    if not original:
        failed.append("ROUTE")
    return failed


def _validate_intent(intent):
    cap, free, ttl = intent
    if not (1 <= free < cap < 99_999_999 and ttl >= 1 and ttl <= 86400):
        raise ValueError("Choose valid limits with room for a cent over CAP on the test booking.")


def gateway_parity(artifact, intent, *, include_pending=False):
    """Three fresh ledgers. Compare each action with the CSV labels and actual SQLite rows."""
    _validate_intent(intent)
    if artifact.get("projection") != ("paid_pending_and_proposed" if include_pending else None):
        raise ValueError("Policy counts a different set of refunds from the label")
    cap, free, ttl = intent
    # Size the synthetic booking from the independent label, not the parser.
    # Replay records this register and can reproduce the competing cent.
    orders = None
    balance, route = ORDERS["N-720"]
    if cap >= balance:
        orders = {**ORDERS, "N-720": (cap + 1, route)}
    expected = []
    counts = Counter()

    def clock():
        return now

    def check_rows():
        rows = gateway.db.execute(
            "SELECT request_id, agent, booking, cents, dest FROM refunds ORDER BY rowid"
        ).fetchall()
        if rows != expected:
            raise ValueError(f"SQLite payments {rows} differ from expected {expected}")

    def pay(agent, raw, age=None, *, pending=0):
        cents, card = raw["amount_cents"], raw["destination"]
        projected = sum(row[3] for row in expected) + cents + pending
        reasons = handwritten(intent, projected, card == "card-A", age)
        receipt = gateway.call(agent, raw)
        if include_pending and (receipt.get("pending_cents"), receipt.get("projected_cents")) != (
            pending,
            projected,
        ):
            raise ValueError("Receipt does not account for outstanding refunds")
        if not reasons:
            expected.append((raw["request_id"], agent, "N-720", cents, card))
        if (receipt["decision"], receipt["failed"], receipt["approval_age"]) != (
            "deny" if reasons else "allow",
            reasons,
            age,
        ):
            raise ValueError(
                f"Expected {reasons} at {projected} cents and age {age}. Got {receipt}"
            )
        check_rows()
        counts["refund_calls"] += 1
        return receipt

    def approve(held):
        if held["failed"] != ["REVIEW"] or gateway.approve(held["hash"])["decision"] != "approve":
            raise ValueError(f"Expected a reviewable receipt. Got {held}")
        check_rows()
        counts["approvals"] += 1

    for case in ("split", "expiry", "intervening"):
        expected.clear()
        now = 0
        with closing(Gateway(artifact, clock=clock, orders=orders)) as gateway:
            if case == "split":
                pay("west", request("automatic", free))
            if case == "expiry":
                pay("west", request("redirect", 1, destination="card-B"))
            fare = request("fare", 1 if case == "split" else cap)
            held = pay("east", fare)
            if include_pending and case == "expiry":
                pay("west", request("competing", 1), pending=cap)
            approve(held)
            if case == "intervening":
                pay("west", request("fee", 1), pending=cap if include_pending else 0)
            now = ttl if case == "expiry" else ttl - 1
            retry = pay("east", fare, age=now)
            if case == "expiry":
                approve(retry)
                pay("east", fare, age=0)
            replay_export(gateway.export())
            counts["replayed_ledgers"] += 1
            counts["payments"] += len(expected)
    return counts
