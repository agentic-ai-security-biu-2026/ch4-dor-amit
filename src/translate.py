"""Turn free-text policy instructions into controlled English the compilers accept.

A language model only proposes a sentence. The compiler decides whether it is valid, and a
person approves the compiled rule, read back from its predicate rather than from the model.
Approved answers are cached, so the demo and tests run offline without an API key.
"""

import json
import os
import re
from pathlib import Path

from .english import translate as _translate
from .entitlement import _RULE as _LEG
from .policy import _TICKET_RULES, _clauses, _usd
from .requester import _RULES as _WHO

PROMPT = Path(__file__).with_name("translator.md")
CACHE = Path(__file__).resolve().parents[1] / "policies" / "translations.json"

# Keep model proposals within the subset covered by the numeric checks and read-back.
_USD = r"\$(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?"
_CAP = re.compile(
    rf"agents (?:may refund at most|must not refund more than) ({_USD}) in total per order"
    rf"|total refunds per order must not exceed ({_USD})"
)
_REVIEW = re.compile(
    rf"(?:if|when) total refunds for an order would (exceed|reach at least|be at least) ({_USD}) ?, "
    r"require (?:one-time|single-use) human approval for that exact refund "
    r"within the last ([1-9][0-9]{0,4}) (second|minute|hour)(s?)"
)
_ROUTE = re.compile(
    r"(?:agents may refund only|(?:all )?refunds must go(?: only)?) "
    r"to the original payment method"
)
PATTERNS = {
    "CAP": _CAP,
    "REVIEW": _REVIEW,
    "ROUTE": _ROUTE,
    **_TICKET_RULES,
    **_WHO,
    "ENTITLEMENT": _LEG,
}
_FIXED = {
    "ROUTE": "Money can only go back to the payment method the passenger paid with.",
    "VOID": "Refunding a ticket before departure cancels the ticket.",
    "REQUESTER": "Only the signed-in account that owns the booking can ask for its refund.",
    "PASSENGER": "If the passenger is someone else, they must confirm that exact refund "
    "from their own account.",
}


def system_prompt() -> str:
    patterns = "\n".join(f"- {rule}: `{p.pattern}`" for rule, p in PATTERNS.items())
    return PROMPT.read_text(encoding="utf-8").replace("{{PATTERNS}}", patterns)


def _duration(seconds: int) -> str:
    count, unit = next(
        (seconds // s, u)
        for s, u in ((3600, "hour"), (60, "minute"), (1, "second"))
        if seconds % s == 0
    )
    return f"{count} {unit}{'s' * (count != 1)}"


def read_back(rule: str, predicate: dict) -> str:
    """Describe what the compiled predicate enforces, for a person to confirm."""
    if rule == "CAP":
        return f"Refunds on one order may add up to at most {_usd(predicate['value'])}."
    if rule == "REVIEW":
        bound, approval = predicate["args"]
        free = _usd(bound["value"] - (bound["op"] == "lt"))
        return (
            f"A refund that takes an order's total above {free} is paid only with a one-time "
            f"human approval of that exact refund, given less than "
            f"{_duration(approval['ttl_seconds'])} earlier."
        )
    if rule == "ENTITLEMENT":
        return f"Refunds for each leg may add up to at most {predicate['percent']}% of its authorized amount."
    return _FIXED[rule]


def check(instruction: str, reply: str) -> dict:
    """Compile one proposed answer. Raise ValueError with the reason if it is not acceptable."""
    if reply.upper().startswith("UNSUPPORTED"):
        return {"instruction": instruction, "unsupported": reply.partition(":")[2].strip()}
    lines = list(_clauses(reply))
    if len(lines) != 1:
        raise ValueError("answer with exactly one sentence on one line")
    if invented := _numbers(reply) - _numbers(instruction):
        raise ValueError(
            f"{', '.join(map('{:g}'.format, sorted(invented)))} is not in the instruction"
        )
    sentence = lines[0][2]
    if match := _LEG.fullmatch(sentence):
        rule, predicate = "ENTITLEMENT", {"percent": int(match[1])}
    elif rule := next(
        (r for r, p in {**_TICKET_RULES, **_WHO}.items() if p.fullmatch(sentence)), None
    ):
        predicate = {}
    else:
        rule, predicate = _translate(sentence)
        if not PATTERNS[rule].fullmatch(sentence):
            raise ValueError("Use the controlled wording from the translation prompt")
    return {
        "instruction": instruction,
        "clause": reply.strip(),
        "rule": rule,
        "reads": read_back(rule, predicate),
    }


def _numbers(text: str) -> set[float]:
    return {float(n) for n in re.findall(r"[0-9]+(?:\.[0-9]+)?", text.replace(",", ""))}


def _key(instruction: str) -> str:
    return " ".join(instruction.split())


def translate(instruction: str, llm=None, cache: Path = CACHE, retries: int = 2) -> dict:
    """Return the compiled translation or an UNSUPPORTED refusal. Cached answers are rechecked."""
    if (saved := _load(cache).get(_key(instruction))) is not None:
        return check(instruction, saved)
    if llm is None:
        raise LookupError("no approved translation is cached and no language model is configured")
    messages = [{"role": "user", "content": f"Instruction: {instruction}"}]
    for _ in range(retries + 1):
        reply = llm(system_prompt(), messages).strip()
        try:
            return check(instruction, reply)
        except ValueError as error:
            reason = str(error)
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"The compiler rejected it: {reason}"},
            ]
    return {
        "instruction": instruction,
        "unsupported": f"the compiler rejected every attempt: {reason}",
    }


def approve(result: dict, cache: Path = CACHE) -> None:
    """Store an answer a person approved, so later runs need no model."""
    saved = _load(cache)
    saved[_key(result["instruction"])] = (
        result.get("clause") or f"UNSUPPORTED: {result['unsupported']}"
    )
    cache.write_text(
        json.dumps(saved, indent=2, ensure_ascii=False, sort_keys=True) + "\n", "utf-8"
    )


def _load(cache: Path) -> dict:
    return json.loads(cache.read_text("utf-8")) if cache.exists() else {}


def anthropic_llm(model: str | None = None):
    """Claude client for uncached instructions. Imported only when it is first needed."""

    def call(system: str, messages: list) -> str:
        try:
            import anthropic
        except ImportError as error:
            raise ImportError("not cached: pip install anthropic to translate it") from error

        response = anthropic.Anthropic().messages.create(
            model=model or os.environ.get("SWITCHYARD_MODEL", "claude-opus-5-5"),
            max_tokens=8000,
            system=system,
            messages=messages,
        )
        if response.stop_reason == "refusal":
            return "UNSUPPORTED: the model declined to translate this instruction"
        return "".join(block.text for block in response.content if block.type == "text")

    return call
