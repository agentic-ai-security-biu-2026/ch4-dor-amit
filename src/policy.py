"""Offline policy compilers and predicate interpreter for the refund gateway."""

import re
from collections.abc import Callable, Iterator

from .io_utils import canonical, digest
from .quantities import ungroup_prices

PENDING_PROJECTION = "paid_pending_and_proposed"

_RISKS = {
    "CAP": "Repeated refunds can exceed the order's payout limit.",
    "REVIEW": "Splitting a refund across agents can bypass human review.",
    "ROUTE": "A redirected refund can divert the passenger's money.",
}
_TICKET_RULES = {
    "VOID": re.compile(r"a pre-departure refund (?:invalidates|voids) the ticket"),
}


_PUNCTUATION = str.maketrans({"’": "'", "‑": "-", "‐": "-"})
_STEP = re.compile(r"(?m)^[ \t]*([1-8])([.)])[ \t]+(?=[a-zA-Z])")
_COORDINATOR = re.compile(r",\s+and\s+", re.IGNORECASE | re.ASCII)


def _numbered(text: str) -> Iterator[tuple[int, str, str]]:
    """Recognize a complete numbered list, retaining each marker in its quote."""
    steps = list(_STEP.finditer(text))
    if not 3 <= len(steps) <= 8 or text[: steps[0].start()].strip():
        return
    for index, step in enumerate(steps, 1):
        if int(step[1]) != index or step[2] != steps[0][2]:
            return
    for index, step in enumerate(steps):
        end = steps[index + 1].start() if index + 1 < len(steps) else len(text)
        start = step.end()
        # Do not split on the period in "1." or on decimal points. A new
        # item always ends the previous sentence, even without a full stop.
        for part in re.split(r"(?<=\.)\s+(?=\S)|;\s*", text[start:end].rstrip()):
            position = text.index(part, start)
            offset = step.start() if start == step.end() else position
            quote = text[offset : position + len(part)]
            line = 1 + len(re.findall(r"\r\n|\r|\n", text[:offset]))
            yield line, quote, part
            start = position + len(part)


def _phrases(text: str, sentences: bool) -> Iterator[tuple[int, str]]:
    """Honor line-based files. Join soft wraps when all sentences have delimiters."""
    if sentences and ("\n" in text or "\r" in text):
        pieces = re.split(r"(?<=\.)[ \t\r\n]+(?=\S)|;[ \t\r\n]*", text)
        if 3 <= len(pieces) <= 8 and any(len(p.strip().splitlines()) > 1 for p in pieces):
            offset = 0
            for piece in pieces:
                quote = piece.strip()
                offset = text.index(quote, offset)
                yield 1 + len(re.findall(r"\r\n|\r|\n", text[:offset])), quote
                offset += len(quote)
            return
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        parts = re.split(r"(?<=\.)[ \t]+(?=\S)|;[ \t]*", raw) if sentences else [raw]
        for quote in parts:
            yield number, quote


def _independent_pair(line: int, quote: str, words: str) -> Iterator[tuple[int, str, str]]:
    """Accept two standalone finance instructions with one shared full stop."""
    from .refund_english import cap_bound, original_route

    # Do not split an approval's restrictions, a list of operands or a
    # conditional whose scope could extend over both instructions.
    if words.count(", and ") != 1 or re.search(
        r"\b(?:if|when|whenever|unless|once|without|until|never|don't|only if)\b", words
    ):
        return
    left, right = words.split(", and ")
    if not (
        (original_route(left) and cap_bound(right)) or (original_route(right) and cap_bound(left))
    ):
        return
    separator = _COORDINATOR.search(quote)
    if separator:
        following = line + len(re.findall(r"\r\n|\r|\n", quote[: separator.end()]))
        yield line, quote[: separator.start()], left
        yield following, quote[separator.end() :], right


def _clauses(text: str, *, sentences: bool = False) -> Iterator[tuple[int, str, str]]:
    """Keep quotes verbatim and normalize only the text used for matching."""
    if type(text) is not str or len(text) > 8192:
        raise ValueError("expected at most 8192 printable ASCII characters, tabs and line breaks")
    scan = text
    if sentences and not text.isascii():
        scan = re.sub(r"(?m)^([ \t]*)•(?=[ \t])", r"\1-", text.translate(_PUNCTUATION))
    if bad := re.search(r"[^ -~\r\n\t]", scan):
        line = 1 + len(re.findall(r"\r\n|\r|\n", text[: bad.start()]))
        raise ValueError(f"line {line}: use printable ASCII, tabs and line breaks only.")
    listed = list(_numbered(text)) if sentences and _STEP.search(text) else []
    for number, quote, words in listed or ((n, q, q) for n, q in _phrases(text, sentences)):
        normalized = " ".join(words.lower().split())
        if sentences:
            if not quote.isascii():
                normalized = normalized.translate(_PUNCTUATION)
            if not listed:
                normalized = re.sub(r"^[-*•] ", "", normalized)
        normalized = normalized.removesuffix(".").rstrip()
        if sentences and ", and " in normalized:
            pair = list(_independent_pair(number, quote, normalized))
            if pair:
                yield from pair
                continue
        yield number, quote, normalized


def _usd(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"


def _combine(parts: list[str], *, review_prices: bool = False) -> str | None:
    """An explicit addition can introduce a cap or a review in the next sentence."""
    from .approval_english import join_approval
    from .english import defined_cap, linked_review, review_after_sum, translate
    from .operands import definition_basis, review_only
    from .refund_english import _INCLUDE_PAIR, original_route, pending_cap

    if review_prices:
        parts = [ungroup_prices(p) for p in parts]
    if definition := defined_cap(parts):
        return definition
    if (
        len(parts) == 2
        and parts[1]
        in (
            "no substitutions are allowed",
            "no other refund destination is permitted",
            "no other destination is allowed",
            "we don't issue refunds any other way",
            "we do not issue refunds any other way",
            "no other payment method is allowed",
        )
        and original_route(parts[0])
    ):
        return parts[0]
    if len(parts) == 2 and (
        re.fullmatch(_INCLUDE_PAIR, parts[1])
        or (parts[1].startswith(("count ", "include ")) and pending_cap(", ".join(parts)))
    ):
        return ", ".join(parts)
    tail = parts[1] if len(parts) == 2 else join_approval(parts[1:])
    if tail and definition_basis(parts[0]) == "paid":
        # The following trigger must still refer to the sum. A paid-only
        # definition cannot introduce a review of pending refunds.
        joined = review_after_sum(parts[0], tail)
        if review_only(parts[0]):
            # A denial can use the same comparison as a review. The stated
            # purpose of this sum rules out interpreting it as a hard limit.
            try:
                rule, _ = translate(joined)
            except ValueError:
                return None
            if rule != "REVIEW":
                return None
        return joined
    if tail and (linked := linked_review(parts[0], tail)):
        return linked
    return join_approval(parts)


def _refund_clauses(
    source: str, *, review_candidate: Callable[[str], bool] | None = None
) -> dict[int, tuple[int, str, str]]:
    """Group only complete rules. Preserve the source even for a tentative reading."""
    from .english import inline_limit, translate

    clauses = [
        (line, quote, inline_limit(words))
        for line, quote, words in _clauses(source, sentences=True)
    ]
    numbered = dict(enumerate(clauses, 1))
    if not 4 <= len(clauses) <= 8 or not all(text for _, _, text in clauses):
        return numbered

    # Track original positions once, including repeated sentences and soft wraps.
    positions = []
    offset = 0
    for _, quote, _ in clauses:
        start = source.index(quote, offset)
        offset = start + len(quote)
        positions.append((start, offset))

    # Each rule can stand alone. A cap may also start with an addition,
    # and a review can have that addition plus up to four sentences.
    prior_cap = prior_review = False
    index = 0
    while index < len(clauses):
        line, _, text = clauses[index]
        last = min(len(clauses), index + 5, index + len(numbered) - 2)
        for end in range(last, index, -1):
            if end == index + 1:
                joined = text
            else:
                joined = _combine(
                    [part[2] for part in clauses[index:end]],
                    review_prices=review_candidate is not None,
                )
                if not joined:
                    continue
            try:
                rule, _ = translate(joined, prior_cap=prior_cap, prior_review=prior_review)
                prior_review |= rule == "REVIEW"
            except ValueError:
                if not (end > index + 1 and review_candidate and review_candidate(joined)):
                    continue
                rule = "REVIEW"
            prior_cap |= rule == "CAP"
            if end > index + 1:
                quote = source[positions[index][0] : positions[end - 1][1]]
                numbered[index + 1] = line, quote, joined
                for following in range(index + 2, end + 1):
                    del numbered[following]
            index = end
            break
        else:
            index += 1

    return numbered


def compile_policy(text: str) -> dict:
    """Require one complete, non-redundant policy. Preserve exact source locations."""
    from .english import translate
    from .refund_english import check_projection, pending_cap

    controls = {}
    normalized = {}
    for number, raw, sentence in _refund_clauses(text).values():
        try:
            rule, predicate = translate(
                sentence, prior_cap="CAP" in controls, prior_review="REVIEW" in controls
            )
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc
        if rule in controls:
            raise ValueError(
                f"line {number}: duplicate {rule} clause. Keep exactly one {rule} "
                f"rule after comparing it with line {controls[rule]['line']}."
            )
        normalized[rule] = sentence
        controls[rule] = {
            "id": rule,
            "line": number,
            "quote": raw,
            "risk": _RISKS[rule],
            "predicate": predicate,
        }
    missing = [rule for rule in _RISKS if rule not in controls]
    if missing:
        raise ValueError(f"missing clauses: {', '.join(missing)}. Add one sentence per rule.")
    artifact = {
        "schema": "northline.refund/v1",
        "tool": "refund",
        "combine": "all",
        "default": "deny",
        "source": text,
        "controls": [controls[rule] for rule in _RISKS],
    }
    pending = bool(pending_cap(normalized["CAP"]))
    check_projection(normalized["REVIEW"], pending=pending)
    if pending:
        artifact["projection"] = PENDING_PROJECTION
    cap, free, _ = limits(artifact)
    cap_line = controls["CAP"]["line"]
    review_line = controls["REVIEW"]["line"]
    if cap < 2:
        bound = controls["CAP"]["predicate"]
        qualifier = "less than " if bound["op"] == "lt" else ""
        raise ValueError(
            f"line {cap_line}: CAP of {qualifier}{_usd(bound['value'])} leaves no room "
            f"for both an automatic and a reviewed total. Allow at least $0.02 "
            f"and check REVIEW on line {review_line}."
        )
    if free < 1:
        raise ValueError(
            f"line {review_line}: REVIEW requires approval even at $0.01. "
            f"Set the first reviewed total between $0.02 and {_usd(cap)} (CAP on line {cap_line})."
        )
    if free >= cap:
        raise ValueError(
            f"line {review_line}: REVIEW first applies at {_usd(free + 1)}. "
            f"CAP on line {cap_line} blocks every total above {_usd(cap)}, even with approval. "
            f"Set the first reviewed total between $0.02 and {_usd(cap)}."
        )
    artifact["digest"] = digest(artifact)
    return artifact


def compile_ticket_policy(text: str) -> dict:
    """Compile the ticket rule: a refund before departure voids the ticket at the gate."""
    rules = {}
    for number, raw, sentence in _clauses(text):
        rule = next(
            (key for key, pattern in _TICKET_RULES.items() if pattern.fullmatch(sentence)), None
        )
        if rule is None:
            raise ValueError(f"line {number}: unrecognized ticket clause")
        if rule in rules:
            raise ValueError(f"line {number}: duplicate {rule} clause")
        rules[rule] = {"id": rule, "line": number, "quote": raw}
    if not rules:
        raise ValueError("missing ticket clauses")
    artifact = {
        "schema": "northline.tickets/v1",
        "source": text,
        "rules": [rules[key] for key in _TICKET_RULES if key in rules],
    }
    artifact["digest"] = digest(artifact)
    return artifact


def load_artifact(artifact: dict) -> dict:
    """Recompile before activation and return a detached, canonical copy."""
    if type(artifact) is not dict:
        raise ValueError("expected a compiled refund policy object")
    return _validated_copy(artifact, compile_policy(artifact.get("source")))


def load_ticket_artifact(artifact: dict) -> dict:
    """Apply the same strict source check to the ticket policy."""
    if type(artifact) is not dict:
        raise ValueError("expected a compiled ticket policy object")
    return _validated_copy(artifact, compile_ticket_policy(artifact.get("source")))


def _validated_copy(artifact: dict, expected: dict) -> dict:
    # Python compares True == 1 and 100 == 100.0. JSON distinguishes all three types.
    try:
        if artifact == expected and canonical(artifact) == canonical(expected):
            return expected
    except (TypeError, RecursionError, ValueError):
        pass
    raise ValueError("artifact does not match its policy source")


def limits(artifact: dict) -> tuple[int, int, int]:
    """Return inclusive cap, inclusive unreviewed maximum (cents) and exclusive TTL (s)."""

    def last_allowed(bound):
        return bound["value"] - int(bound["op"] == "lt")

    cap, review, _ = artifact["controls"]
    bound, approval = review["predicate"]["args"]
    return last_allowed(cap["predicate"]), last_allowed(bound), approval["ttl_seconds"]


def _matches(predicate: dict, facts: dict) -> bool:
    match predicate:
        case {"op": "or", "args": args}:
            return any(_matches(arg, facts) for arg in args)
        case {"op": "fresh", "field": field, "ttl_seconds": ttl}:
            age = facts[field]
            return age is not None and 0 <= age < ttl
        case {"op": "lte", "field": field, "value": bound}:
            return facts[field] <= bound
        case {"op": "lt", "field": field, "value": bound}:
            return facts[field] < bound
        case {"op": "eq", "field": field, "value": value}:
            return facts[field] == value
        case _:
            raise ValueError("unknown predicate")


def evaluate(
    artifact: dict, *, projected_cents: int, original: bool, approval_age: int | None
) -> list[str]:
    """Evaluate a verified artifact against gateway facts. Return every failed rule."""
    if (
        type(projected_cents) is not int
        or projected_cents < 1
        or type(original) is not bool
        or (approval_age is not None and type(approval_age) is not int)
    ):
        raise ValueError("invalid refund facts")
    facts = {"projected_cents": projected_cents, "original": original, "approval_age": approval_age}
    return [c["id"] for c in artifact["controls"] if not _matches(c["predicate"], facts)]
