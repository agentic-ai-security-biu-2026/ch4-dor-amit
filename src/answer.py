"""Check complete policy statements before releasing a customer-service reply.

Controlled English, a small set of whole-sentence paraphrases and plain-English
clauses that the policy reader can map to exact limits pass. An unknown sentence
withholds the entire draft. This is a policy summary, never
an eligibility decision or a promise that a particular payment will succeed.
"""

import json
import re

from .demo import SOURCE, audit, demo
from .english import translate
from .policy import _usd, limits, load_artifact, load_ticket_artifact
from .proposal import _facts, _read_clause
from .quantities import _MONEY, _cents
from .refund_english import mentions_open, pending_cap

REPLIES = SOURCE.parents[1] / "experiments/data/bot_replies.json"
# One specific receipt answers each question, even when a policy edit flips it.
_CASES = {"REVIEW": ("storm", 2), "CAP": ("cap", 4), "ROUTE": ("route", 1), "VOID": ("void", 2)}
_ROUTE = re.compile(
    r"(?:we can only refund to the original payment method(?: you paid with)?"
    r"(?:, so we can't send it to paypal)?|refunds go back to the card you paid with"
    r"|(?:sorry, )?we cannot send refunds to a different card)"
)
_VOID = re.compile(
    r"(?:a refund before departure (?:cancels|invalidates) your ticket"
    r"(?:, so it can no longer be used to travel)?"
    r"|your ticket is no longer valid after a refund before departure"
    r"|a pre-departure refund (?:invalidates|voids) the ticket)"
)
_REVIEW = re.compile(
    rf"total refunds (above|of at least) ({_MONEY}) per (?:order|booking) "
    r"(?:need|require) human approval"
)
_CAP = re.compile(rf"the maximum refund is ({_MONEY}) per (?:order|booking)")


def _summaries(artifact, rules):
    """One self-contained sentence per rule, usable on its own or in a full reply."""
    cap, free, ttl = limits(artifact)
    basis = "paid refunds and this request"
    if "projection" in artifact:
        basis = "paid refunds, other pending refunds and this request"
    parts = {
        "CAP": f"The limit per booking is {_usd(cap)} including {basis}.",
        "REVIEW": (
            f"If {basis} on one booking exceed {_usd(free)}, "
            "a person must approve this exact refund for one use "
            f"less than {ttl} {'second' if ttl == 1 else 'seconds'} before payment."
        ),
        "ROUTE": "Refunds go only to the original payment method.",
    }
    if "VOID" in rules:
        parts["VOID"] = "A refund before departure cancels your ticket."
    return parts


def _check(text, artifact, rules):
    """Recognize a complete sentence or give a reason to withhold it."""
    cap, free, _ = limits(artifact)
    pending = "projection" in artifact
    if _ROUTE.fullmatch(text):
        return "ROUTE", None
    if _VOID.fullmatch(text):
        return "VOID", None if "VOID" in rules else "No ticket invalidation rule is active."
    if match := _REVIEW.fullmatch(text):
        last = _cents(match[2]) - (match[1] == "of at least")
        rule, same, includes_pending = "REVIEW", last == free, False
    elif match := _CAP.fullmatch(text):
        rule, same, includes_pending = "CAP", _cents(match[1]) == cap, False
    elif re.fullmatch(rf"each refund of up to {_MONEY} is automatic", text):
        return "REVIEW", f"Review starts at {_usd(free + 1)} across the whole booking."
    else:
        # Consume the entire statement. A true fragment cannot validate an
        # additional claim, negation, changed approval time or exception.
        try:
            rule, predicate = translate(text)
        except ValueError:
            read = _read(text, rules)
            if read is None:
                return _keyword_correction(text)
            rule, same = read
        else:
            same = predicate == rules[rule]["predicate"]
        includes_pending = bool(pending_cap(text)) if rule == "CAP" else mentions_open(text)
    if rule != "ROUTE" and includes_pending != pending:
        return rule, "The statement does not match how pending refunds are counted."
    if not same:
        return rule, f"The statement differs from the enforced {rule} rule."
    return rule, None


def _keyword_correction(text):
    """Keywords can select a correction. They can never release a reply."""
    if re.search(r"\b(?:paypal|another card|different card|original card)\b", text):
        return "ROUTE", "Only the original payment method is permitted."
    if re.search(r"\b(?:ticket|ride|board)\b", text):
        return "VOID", "The checker cannot verify this ticket claim."
    if re.search(r"\b(?:override|maximum|cap|order limit)\b", text):
        return "CAP", "The checker cannot verify this refund limit."
    if re.search(r"\b(?:approval|automatic|review)\b", text):
        return "REVIEW", "The checker cannot verify this approval condition."
    return None, "The checker cannot verify the whole statement."


def _read(text, rules):
    """Read a plain-English clause into exact limits. Return the rule and whether it matches."""
    try:
        name, facts = _read_clause(text, {})
    except ValueError:
        return None
    rule = name.upper()
    if rule not in rules or "warning" in facts:
        return None
    facts = {k: v for k, v in facts.items() if k != "inferred"}
    return rule, facts == _facts(name, rules[rule]["predicate"])


def check_reply(artifact: dict, reply: str, tickets: dict | None = None) -> dict:
    """Return customer text in reply. Source citations and withheld input are for audit only."""
    if type(reply) is not str or not reply.strip() or len(reply) > 8192:
        raise ValueError("Expected a nonempty reply of at most 8192 characters")
    artifact = load_artifact(artifact)
    rules = {c["id"]: c for c in artifact["controls"]}
    result = {"policy": artifact["digest"], "verified": [], "problems": []}
    if tickets is not None:
        tickets = load_ticket_artifact(tickets)
        result["ticket_policy"] = tickets["digest"]
        rules.update({r["id"]: r for r in tickets["rules"]})
    summaries = _summaries(artifact, rules)
    exact = {sentence: (rule, None) for rule, sentence in summaries.items()}
    for statement in re.split(r"(?<=[.!?])\s+", reply.strip()):
        text = " ".join(statement.lower().replace("’", "'").split()).removesuffix(".")
        try:
            rule, why = exact.get(statement) or _check(text, artifact, rules)
        except ValueError:
            rule, why = None, "Invalid amount."
        entry = {"statement": statement, "rule": rule}
        if rule in rules:
            entry.update(line=rules[rule]["line"], quote=rules[rule]["quote"])
        if why:
            result["problems"].append({**entry, "why": why})
        else:
            result["verified"].append(entry)
    if result["problems"]:
        ids = {p["rule"] for p in result["problems"]}
        if not ids <= summaries.keys():
            ids = summaries.keys()
        replacement = " ".join(sentence for rule, sentence in summaries.items() if rule in ids)
        return {**result, "verdict": "replace", "reply": replacement, "withheld": reply}
    return {**result, "verdict": "pass", "reply": reply}


def examples() -> dict[str, dict]:
    return {
        _CASES[case["scenario"]][0]: case
        for case in json.loads(REPLIES.read_text(encoding="utf-8"))
    }


def replay(artifact: dict) -> list[dict]:
    """Pair recorded replies with independently replayed payment and boarding receipts."""
    results = []
    for name, case in examples().items():
        scenario = case["scenario"]
        seq = _CASES[scenario][1]
        bundle = demo(artifact, name)
        event = bundle["events"][seq - 1]
        results.append(
            {
                "scenario": scenario,
                "question": case["question"],
                "head": audit(bundle),
                "gate": {key: event[key] for key in ("seq", "hash", "label", "decision", "failed")},
                "replies": [
                    {"kind": kind, **check_reply(artifact, case[kind], bundle.get("tickets"))}
                    for kind in ("wrong", "correct")
                ],
            }
        )
    return results
