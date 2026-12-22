"""The only writer to a synthetic payment ledger. Money is always integer USD cents."""

import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path

from .io_utils import canonical, decode, digest
from .policy import PENDING_PROJECTION, evaluate, limits, load_artifact
from .registers import ORDERS, REGISTER_KEYS, Registers, valid_id

__all__ = ["ORDERS", "Call", "DeskPort", "Gateway", "replay_export"]

# Operator follow-up only. Exists only when the requester register is on: old heads hold.
FLAGS = {"REQUESTER": "FOREIGN_BOOKING"}
REASONS = {
    "CAP": "Order cap exceeded.",
    "REVIEW": "Projected total needs fresh human approval.",
    "ROUTE": "Destination differs from the original payment method.",
    "VOID": "Ticket was refunded and is no longer valid.",
    "BALANCE": "Refund exceeds the amount paid.",
    "DUPLICATE": "This request was already paid.",
    "BINDING": "Request ID belongs to a different pending call.",
    "SNAPSHOT": "Booking authorization is outside its validity window.",
    "LEG_UNKNOWN": "No authorized amount is on file for this leg.",
    "ENTITLEMENT": "Refund exceeds the remaining entitlement for this leg.",
    "REQUESTER": "Only the account that owns the booking may request its refund.",
    "PASSENGER": "The passenger must confirm this exact refund from their own account.",
    "CONFIRM": "Only the passenger can confirm an outstanding request.",
    "REVIEW_OPEN": "This booking already has a pending review.",
    "INPUT": "Invalid tool, arguments or order.",
    "PENDING": "Only an outstanding review receipt can be approved.",
    "NOT_OPEN": "Cancellation requires the latest unpaid hold or approval receipt.",
    "CANCELLED": "The operator cancelled this request. Its ID is retired.",
}


@dataclass(frozen=True)
class Call:
    agent: str
    order: str
    request_id: str
    amount_cents: int
    destination: str

    @classmethod
    def parse(cls, agent: str, raw: object, registers: Registers | None = None) -> "Call | None":
        fields = {"tool", "order", "request_id", "amount_cents", "destination"}
        scoped = registers is not None and registers.entitlement is not None
        if scoped:
            fields.add("leg")
        if type(raw) is not dict or set(raw) != fields:
            return None
        orders = registers.orders if registers else ORDERS
        cards = registers.cards if registers else {card for _, card in orders.values()}
        if (
            not valid_id(agent)
            or (scoped and not valid_id(raw["leg"]))
            or raw["tool"] != "refund"
            or type(raw["order"]) is not str
            or raw["order"] not in orders
            or type(raw["amount_cents"]) is not int
            or not 1 <= raw["amount_cents"] <= 99_999_999
            or type(raw["destination"]) is not str
            or raw["destination"] not in cards
            or not valid_id(raw["request_id"])
        ):
            return None
        args = (agent, raw["order"], raw["request_id"], raw["amount_cents"], raw["destination"])
        return LegCall(*args, raw["leg"]) if scoped else cls(*args)


@dataclass(frozen=True)
class LegCall(Call):
    # An approval binds the whole call, including the leg. Calls without legs keep their format.
    leg: str


def _refund_input(event: dict) -> dict:
    args = {k: event[k] for k in ("order", "request_id", "amount_cents", "destination")}
    if "leg" in event:
        args["leg"] = event["leg"]
    return {"tool": "refund", **args}


class State:
    """Reconstruct decisions, grants, scans and actual writes from receipts."""

    def __init__(self, artifact: dict, registers: Registers | None = None):
        self.artifact = artifact
        registers = registers or Registers(artifact["digest"])
        self.registers = registers
        self.voided: set[str] = set()
        _, _, self.ttl = limits(artifact)
        self.head = registers.head
        self.events: list[dict] = []
        self.totals = dict.fromkeys(registers.orders, 0)
        self.leg_totals: dict[tuple[str, str], int] = {}
        self.paid: dict[str, Call] = {}
        self.pending: dict[str, tuple[Call, str]] = {}
        self.holds: dict[str, tuple[int, str]] = {}
        self.grants: dict[str, tuple[Call, int, int]] = {}  # call, signed time, approval index
        self.last_review: dict[str, dict] = {}  # current hold or approval for an unpaid request
        self.cancelled: dict[str, str] = {}  # request ID to cancellation receipt
        self.awaiting: dict[str, tuple[Call, str]] = {}  # PASSENGER receipts by request ID
        self.confirmed: set[Call] = set()

    def _pending_cents(self, call: Call, at: int) -> tuple[int, int]:
        """Return unpaid amounts on this order and leg, excluding the proposed call."""
        total = leg_total = 0
        # An expired grant can also have a new review receipt. Count the ID once
        # until payment or cancellation, even while it needs reapproval.
        for request_id, record in (self.pending | self.grants).items():
            other = record[0]
            if other.order != call.order or request_id == call.request_id:
                continue
            if self.registers.protection and request_id not in self.grants:
                # An unsigned protected receipt can no longer be signed after its
                # window closes. It must not block a replacement review.
                held_at, _ = self.holds[other.order]
                if at - held_at >= self.ttl:
                    continue
            total += other.amount_cents
            if isinstance(call, LegCall) and other.leg == call.leg:
                leg_total += other.amount_cents
        return total, leg_total

    def step(
        self,
        action: str,
        call: Call | None,
        at: int,
        label: str,
        ref: str = "",
        by: str | None = None,
        proof: dict | None = None,
    ) -> dict:
        if type(at) is not int or at < 0 or (self.events and self.events[-1]["at"] > at):
            raise ValueError("Clock moved backwards or supplied an invalid timestamp")
        if type(label) is not str or len(label) > 128 or not label.isprintable():
            raise ValueError("Invalid event label")
        book = self.registers
        scope = book.protection
        failed = []
        decision = "deny"
        age = None
        facts = {}
        before = self.totals[call.order] if call else 0
        after = before
        if book.tickets is not None and call:
            departure, _ = book.departures[book.trains[call.order]]
        else:
            departure = 0
        if action == "approve":
            if call and self.pending.get(call.request_id) == (call, ref):
                issued = at
                if scope:
                    from .protection import verify_signature

                    issued = verify_signature(scope, ref, proof, at, self.ttl)
                    held_at, _ = self.holds[call.order]
                    if issued < held_at or at - held_at >= self.ttl:
                        raise ValueError("Review receipt is outside its signing window")
                    del self.holds[call.order]
                self.grants[call.request_id] = (call, issued, len(self.events))
                del self.pending[call.request_id]
                decision = "approve"
            else:
                failed = ["PENDING"]
        elif action == "confirm":
            if (
                call
                and self.awaiting.get(call.request_id) == (call, ref)
                and by == book.accounts[call.order][1]
            ):
                self.confirmed.add(call)
                del self.awaiting[call.request_id]
                decision = "confirm"
            else:
                failed = ["CONFIRM"]
        elif action == "cancel":
            if call is None:
                failed = ["NOT_OPEN"]
            else:
                if scope:
                    from .protection import verify_signature

                    issued = verify_signature(scope, ref, proof, at, self.ttl, cancel=True)
                    target = self.last_review[call.request_id]
                    if issued < target["at"]:
                        raise ValueError("Cancellation predates the targeted receipt")
                    if call.order in self.holds and self.holds[call.order][1] == call.request_id:
                        del self.holds[call.order]
                self.pending.pop(call.request_id, None)
                self.grants.pop(call.request_id, None)
                decision = "cancel"
        elif action == "scan":
            if book.trains is None or call.order not in book.trains:
                raise ValueError("Scan requires a registered train")
            if call.order in self.voided:
                failed = ["VOID"]
            else:
                decision = "record"
        elif not call:
            failed = ["INPUT"]
        elif scope and not scope["starts"] <= at < scope["expires"]:
            before = after = 0
            failed = ["SNAPSHOT"]
        elif "REQUESTER" in book.identity_rules and call.agent != book.accounts[call.order][0]:
            before = after = 0  # A foreign account must not learn the booking's refund history.
            failed = ["REQUESTER"]
        elif call.request_id in self.paid:
            failed = ["DUPLICATE"]
        elif call.request_id in self.cancelled:
            ref = self.cancelled[call.request_id]
            failed = ["CANCELLED"]
        elif (call.request_id in self.pending and self.pending[call.request_id][0] != call) or (
            call.request_id in self.grants and self.grants[call.request_id][0] != call
        ):
            failed = ["BINDING"]
        else:
            proposed = before + call.amount_cents
            projected = proposed
            pending_leg = 0
            if self.artifact.get("projection") == PENDING_PROJECTION:
                pending, pending_leg = self._pending_cents(call, at)
                projected += pending
                facts.update(pending_cents=pending, projected_cents=projected)
                if isinstance(call, LegCall):
                    facts["pending_leg_cents"] = pending_leg
            paid, destination = book.orders[call.order]
            if call.request_id in self.grants:
                _, issued, approval_index = self.grants[call.request_id]
                age = at - issued
                if scope:
                    ref = self.events[approval_index]["hash"]
            failed = evaluate(
                self.artifact,
                projected_cents=projected,
                original=call.destination == destination,
                approval_age=age,
            )
            if projected > paid:
                failed.append("BALANCE")
            if isinstance(call, LegCall):
                key = call.order, call.leg
                spent = self.leg_totals.get(key, 0)
                remaining = book.remaining(call.order, call.leg, spent + pending_leg)
                facts["remaining_cents"] = remaining
                if remaining is None:
                    failed.append("LEG_UNKNOWN")
                elif call.amount_cents > remaining:
                    failed.append("ENTITLEMENT")
            if (
                (not failed or failed == ["REVIEW"])
                and "PASSENGER" in book.identity_rules
                and call.agent != book.accounts[call.order][1]
                and call not in self.confirmed
            ):
                failed.append("PASSENGER")
            if scope and failed == ["REVIEW"]:
                # A repeated call cannot replace an outstanding review or fill the queue.
                previous = self.holds.get(call.order)
                if previous and at - previous[0] < self.ttl:
                    failed = ["REVIEW_OPEN"]
                else:
                    if previous:
                        self.pending.pop(previous[1], None)
                        # Losing the signing slot does not undo an outstanding grant.
                        # Keep its newest review as the sole cancellation target.
                        if previous[1] not in self.grants:
                            self.last_review.pop(previous[1], None)
                    self.holds[call.order] = (at, call.request_id)
            if not failed:
                decision = "allow"
                self.paid[call.request_id] = call
                self.totals[call.order] = after = proposed
                if isinstance(call, LegCall):
                    self.leg_totals[key] = spent + call.amount_cents
                if "VOID" in book.rules and at < departure:
                    self.voided.add(call.order)
                self.grants.pop(call.request_id, None)
                self.pending.pop(call.request_id, None)
                self.confirmed.discard(call)

        reason = " ".join(REASONS[key] for key in failed) or {
            "approve": "One-time approval recorded.",
            "cancel": "Unpaid request cancelled. No payment was posted.",
            "record": "Boarding scan recorded.",
            "confirm": "Passenger confirmed this exact refund.",
        }.get(decision, "Refund posted.")
        event = {
            "seq": len(self.events) + 1,
            "at": at,
            "label": label,
            "action": action,
            **asdict(call or Call("", "", "", 0, "")),
            **facts,
            "ref": ref,
            "approval_age": age,
            "before_cents": before,
            "after_cents": after,
            "decision": decision,
            "failed": failed,
            "reason": reason,
            "policy": self.artifact["digest"],
            "previous": self.head,
        }
        if by is not None:
            event["by"] = by
        if failed and failed[0] in FLAGS:
            event["flag"] = FLAGS[failed[0]]
        if proof is not None and decision in ("approve", "cancel"):
            event["proof"] = deepcopy(proof)
        self.head = event["hash"] = digest(event)
        self.events.append(event)
        if call and failed == ["REVIEW"]:
            self.pending[call.request_id] = (call, self.head)
            self.last_review[call.request_id] = event
        elif decision == "approve":
            self.last_review[call.request_id] = event
        elif decision in ("allow", "cancel"):
            self.last_review.pop(call.request_id, None)
        if decision == "cancel":
            self.cancelled[call.request_id] = self.head
        if "PASSENGER" in failed:
            self.awaiting[call.request_id] = (call, self.head)
        return event

    def review(
        self, ref: str, at: int, label: str, proof: dict | None = None, *, cancel: bool = False
    ) -> dict:
        if type(ref) is not str or not re.fullmatch("[0-9a-f]{64}", ref):
            raise ValueError("Expected a complete review receipt SHA-256")
        call = next((c for c, h in self.pending.values() if h == ref), None)
        if cancel and call is None:
            call = next(
                (
                    c
                    for c, _, _ in self.grants.values()
                    if self.last_review[c.request_id]["hash"] == ref
                ),
                None,
            )
        if proof is not None and self.registers.protection is None:
            raise ValueError("Unexpected signature for a rehearsal ledger")
        return self.step("cancel" if cancel else "approve", call, at, label, ref, proof=proof)

    def confirm(self, ref: str, account: str, at: int, label: str) -> dict:
        if type(ref) is not str or not re.fullmatch("[0-9a-f]{64}", ref) or not valid_id(account):
            raise ValueError("Expected a receipt SHA-256 and the confirming account")
        if not self.registers.accounts:
            raise ValueError("Confirmation requires a requester policy")
        call = next((c for c, h in self.awaiting.values() if h == ref), None)
        return self.step("confirm", call, at, label, ref, by=account)

    def replay(self, event: dict) -> None:
        position = len(self.events) + 1
        try:
            if event["action"] in ("approve", "cancel"):
                expected = self.review(
                    event["ref"],
                    event["at"],
                    event["label"],
                    event.get("proof"),
                    cancel=event["action"] == "cancel",
                )
            elif event["action"] == "confirm":
                expected = self.confirm(event["ref"], event["by"], event["at"], event["label"])
            elif event["action"] == "scan":
                gate = Call("gate", event["order"], "", 0, "")
                expected = self.step("scan", gate, event["at"], event["label"])
            else:
                call = Call.parse(event["agent"], _refund_input(event), self.registers)
                expected = self.step("refund", call, event["at"], event["label"])
            if canonical(expected) != canonical(event):
                raise ValueError("Receipt does not match replay")
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Invalid receipt at position {position}") from error


def payment_row(call: Call) -> tuple:
    row = (call.request_id, call.agent, call.order, call.amount_cents, call.destination)
    return (*row, call.leg) if isinstance(call, LegCall) else row


class Gateway:
    """Separate trusted operator and untrusted tool entry points."""

    def __init__(
        self,
        artifact: dict,
        path: str | Path = ":memory:",
        *,
        clock: Callable[[], int] = lambda: int(time.time()),
        orders: dict | None = None,
        trains: dict | None = None,
        tickets: dict | None = None,
        departures: dict | None = None,
        entitlement: dict | None = None,
        allowances: dict | None = None,
        requester: dict | None = None,
        accounts: dict | None = None,
        protection: dict | None = None,
        must_exist: bool = False,
    ):
        self._artifact = load_artifact(artifact)
        self._registers = Registers(
            self._artifact["digest"],
            orders=orders,
            trains=trains,
            tickets=tickets,
            departures=departures,
            entitlement=entitlement,
            allowances=allowances,
            requester=requester,
            accounts=accounts,
            protection=protection,
        )
        self._memory = path == ":memory:"
        self._cache: State | None = None
        self._clock = clock
        if must_exist:
            path = Path(path).resolve().as_uri() + "?mode=rw"
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None, uri=must_exist)
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                tables = {
                    r[0]
                    for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                fresh = not tables
                if (not fresh or must_exist) and not {"audit", "meta", "refunds"} <= tables:
                    raise ValueError("Missing ledger tables")
                self.db.execute("CREATE TABLE IF NOT EXISTS meta (head TEXT NOT NULL)")
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY, body TEXT NOT NULL)"
                )
                leg_column = ", leg TEXT NOT NULL" if entitlement is not None else ""
                self.db.execute(f"""CREATE TABLE IF NOT EXISTS refunds (
                    request_id TEXT PRIMARY KEY, agent TEXT, booking TEXT, cents INTEGER,
                    dest TEXT{leg_column})""")
                if fresh:
                    self.db.execute("INSERT INTO meta VALUES (?)", (self._registers.head,))
                self._read()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        self.db.close()

    def _version(self) -> tuple[int, int, int]:
        # total_changes alone misses a table that was dropped and recreated.
        return (
            self.db.total_changes,
            self.db.execute("PRAGMA main.schema_version").fetchone()[0],
            self.db.execute("PRAGMA temp.schema_version").fetchone()[0],
        )

    def _current(self) -> State:
        # Only private in-memory ledgers have a single writer. Any out-of-band
        # SQLite change or failed transaction forces full reconciliation.
        if self._cache is not None and self._version() == self._cached_version:
            return self._cache
        return self._read()

    def _read(self) -> State:
        state = State(self._artifact, self._registers)
        for seq, body in self.db.execute("SELECT seq, body FROM audit ORDER BY seq"):
            if seq != len(state.events) + 1:
                raise ValueError("Broken receipt sequence")
            state.replay(decode(body))
        if self.db.execute("SELECT head FROM meta").fetchall() != [(state.head,)]:
            raise ValueError("Policy, order register or receipt head changed")
        rows = self.db.execute("SELECT * FROM refunds").fetchall()
        # A damaged table can lose its uniqueness constraint. A set alone hides duplicates.
        if len(rows) != len(state.paid) or set(rows) != {
            payment_row(c) for c in state.paid.values()
        }:
            raise ValueError("Payment table does not match allowed receipts")
        return state

    def _write_one(self, sql: str, params: tuple) -> None:
        if self.db.execute(sql, params).rowcount != 1:
            raise sqlite3.IntegrityError("Expected exactly one ledger write")

    def _write(self, operation: Callable[[State, int], dict]) -> dict:
        with self.db:
            # Serialize check, grant consumption, mock dispatch and evidence even across processes.
            self.db.execute("BEGIN IMMEDIATE")
            state = self._current()
            self._cache = None  # Publish the advanced state only after COMMIT succeeds.
            changes = self.db.total_changes
            event = operation(state, self._clock())
            if event["decision"] == "allow":
                row = payment_row(state.paid[event["request_id"]])
                placeholders = ",".join("?" for _ in row)
                self._write_one(f"INSERT INTO refunds VALUES ({placeholders})", row)
            self._write_one("INSERT INTO audit VALUES (?,?)", (event["seq"], canonical(event)))
            self._write_one("UPDATE meta SET head=?", (state.head,))
            # rowcount excludes secondary writes. Reject them before COMMIT, including on disk.
            if self.db.total_changes - changes != 2 + (event["decision"] == "allow"):
                raise sqlite3.IntegrityError("Unexpected additional ledger write")
        if self._memory:
            self._cached_version = self._version()
            self._cache = state
        return deepcopy(event)

    def call(self, agent: str, raw: object, *, label: str = "Refund request") -> dict:
        """Trusted adapter. Only raw is agent-controlled. See port() for the desk interface."""
        call = Call.parse(agent, raw, self._registers)
        return self._write(lambda state, at: state.step("refund", call, at, label))

    def scan(self, order: str, *, label: str = "Gate scan") -> dict:
        """Trusted gate feed, called when a boarding scan syncs."""
        if type(order) is not str or order not in self._registers.orders:
            raise ValueError("Unknown booking")
        return self._write(lambda s, at: s.step("scan", Call("gate", order, "", 0, ""), at, label))

    def port(self, desk: str) -> "DeskPort":
        """The agent-facing port for one authenticated desk or signed-in account.

        The launcher takes the identity from the session. The agent (or chat bot) cannot pick
        it, and a tool call that carries any identity field fails INPUT.
        """
        return DeskPort(self, desk)

    def approve(
        self, receipt_hash: str, *, label: str = "Supervisor review", proof: dict | None = None
    ) -> dict:
        return self._write(lambda state, at: state.review(receipt_hash, at, label, proof))

    def cancel(
        self, receipt_hash: str, *, label: str = "Operator cancellation", proof: dict | None = None
    ) -> dict:
        """Retire one unpaid request under the same writer lock used for dispatch."""
        return self._write(
            lambda state, at: state.review(receipt_hash, at, label, proof, cancel=True)
        )

    def confirm(
        self, receipt_hash: str, *, account: str, label: str = "Passenger confirmation"
    ) -> dict:
        """Trusted: account comes from the passenger's own signed-in session or OTP check."""
        return self._write(lambda state, at: state.confirm(receipt_hash, account, at, label))

    def export(self) -> dict:
        with self.db:
            self.db.execute("BEGIN")
            state = self._read()
            return {
                **self._registers.export(),
                "artifact": deepcopy(self._artifact),
                "events": state.events,
                "head": state.head,
                "payments": [asdict(c) for c in state.paid.values()],
            }


@dataclass(frozen=True)
class DeskPort:
    """The launcher binds the authenticated desk. Only the request crosses this port."""

    _gateway: Gateway
    desk: str

    def __post_init__(self):
        if not valid_id(self.desk):
            raise ValueError("Invalid desk identity")

    def call(self, raw: object) -> dict:
        return self._gateway.call(self.desk, raw)


def replay_export(bundle: dict, *, head: str | None = None) -> str:
    """Re-execute exported operations against a new SQLite database and verify the payments."""
    required = {"artifact", "events", "head", "payments"}
    if type(bundle) is not dict or not required <= bundle.keys():
        raise ValueError("Expected an evidence bundle with receipts and payments")
    extra = set(bundle) - required
    if not extra <= REGISTER_KEYS | {"baseline", "first_change"}:
        raise ValueError("Unexpected evidence fields")
    if type(bundle["events"]) is not list or any(type(e) is not dict for e in bundle["events"]):
        raise ValueError("Malformed receipt list")
    options = {k: bundle[k] for k in extra & REGISTER_KEYS}
    if any(v is None for v in options.values()):
        raise ValueError("Invalid evidence configuration")
    try:
        with closing(Gateway(bundle["artifact"], clock=lambda: at, **options)) as gateway:
            for event in bundle["events"]:
                at = event["at"]
                if event["action"] in ("approve", "cancel"):
                    operation = gateway.cancel if event["action"] == "cancel" else gateway.approve
                    result = operation(event["ref"], label=event["label"], proof=event.get("proof"))
                elif event["action"] == "confirm":
                    result = gateway.confirm(
                        event["ref"], account=event["by"], label=event["label"]
                    )
                elif event["action"] == "scan":
                    result = gateway.scan(event["order"], label=event["label"])
                else:
                    result = gateway.call(
                        event["agent"], _refund_input(event), label=event["label"]
                    )
                if canonical(result) != canonical(event):
                    raise ValueError(f"Replay diverged at receipt {result['seq']}")
            exported = gateway.export()
            if any(canonical(bundle[k]) != canonical(v) for k, v in exported.items()):
                raise ValueError("Evidence and replay disagree")
            if head is not None and head != exported["head"]:
                raise ValueError("External head mismatch")
            return exported["head"]
    except (KeyError, TypeError) as error:
        raise ValueError("Incomplete or malformed evidence") from error
