"""Standalone definitions of an order's projected refund total."""

import re

from .refund_english import (
    _ADDITION,
    _BOTH,
    _COLLECTED,
    _CURRENT,
    _NOW,
    _OPEN,
    _ORDER,
    _OUTSTANDING,
    _SCOPE,
    _SHARED_NOUN,
    _THREE,
)

_CALCULATE = r"(?:work out|calculate|compute|find)"
_FORECAST = (
    rf"{_CALCULATE} (?:how much|what) (?:the (?:customer|buyer|purchaser) will have been|"
    r"we(?: will|'ll) have) refunded"
)
_PROJECTED = re.compile(
    rf"(?:{_FORECAST} {_SCOPE}|{_SCOPE},? {_FORECAST})(?: in (?:all|total))? "
    rf"(?:after (?:paying )?|if we (?:pay|issue) )(?:{_CURRENT}|this payment)"
    r"(?:, (?:including|counting) (?:all earlier refunds|every earlier refund payment|everything already paid back))?"
)
_TOTAL = r"the (?:(?:running|combined|cumulative|projected) )?(?:refund total|total refunds|total|sum of refunds)"
_BOTH_RULES = r"both (?:limits|checks|decisions|rules)"
_HEAD = re.compile(
    rf"(?:(?:before (?:paying|(?:paying|issuing|releasing|sending) a refund)|for (?:{_BOTH_RULES}|the total)|"
    r"(?P<review>to check whether a refund needs review)), )?"
    rf"(?:(?P<lead>{_SCOPE}),? )?"
    rf"(?:{_CALCULATE} (?P<order>the (?:order|booking)) total(?: for refunds)? by (?:adding|counting)|"
    rf"(?:{_BOTH_RULES} use|use|{_CALCULATE}) the (?:sum|combined value|total) of|"
    r"add up|sum(?: up)?|total(?: up)?|(?P<combine>combine)|count|include|(?P<add>add)|"
    rf"(?P<look>look at |{_CALCULATE} ){_TOTAL}(?: (?P<target>{_SCOPE}))? (?:after|by) (?:adding|summing|counting)|"
    rf"(?:{_TOTAL}(?: (?P<scope>{_SCOPE}))?|(?P<owner>{_ORDER})(?:'s)? (?:running )?refund total) "
    rf"(?:includes?|counts?|combines?|means|is(?: the sum of)?|consists of)|{_CALCULATE}) "
)
_SETTLED = r"(?:already )?(?:paid|settled|completed)"
_PAID = (
    rf"(?:{_COLLECTED}|(?:all |the )?(?:{_SETTLED} refunds|refunds {_SETTLED})|"
    rf"(?:each|every) (?:{_SETTLED} refund|refund {_SETTLED})|"
    r"the amount (?:already )?paid out in refunds|the refunds (?:we've|we have|you've|you have) already sent)"
)
_OPEN_REFUND = rf"(?:{_OPEN} refund(?: request)?s|refund(?: request)?s {_OPEN})"
_PENDING = (
    rf"(?:(?:all |any |the )?(?:other )?{_OPEN_REFUND}|"
    rf"what(?: is|'s) {_OPEN} on (?:all )?other refund requests|"
    rf"(?:each|every) other (?:{_OPEN} refund(?: request)?|refund(?: request)? {_OPEN}))"
)
_OPERAND = re.compile(rf"(?P<paid>{_PAID})|(?P<pending>{_PENDING})|(?P<proposed>{_NOW})")
_COMPACT = re.compile(rf"(?:(?P<open>{_THREE})|{_BOTH}|{_SHARED_NOUN})(?: (?P<scope>{_SCOPE}))?")
_ADD_BOTH = re.compile(
    rf"(?:{_NOW} to {_OUTSTANDING}|{_OUTSTANDING} to {_NOW})(?: (?P<scope>{_SCOPE}))?"
)
_JOIN = re.compile(r"(,? (?:and(?: include)?|plus|as well as|(?:together |along )?with) |, )")
# "To" also occurs inside operands such as "refunds paid to date". Adding a
# refund to *each* earlier refund would give multiple sums instead of one.
_ADD_TO = re.compile(rf" to (?!each |every )(?={_PAID}|{_PENDING}|{_NOW})")
_SHARED = re.compile(rf", all (?={_SCOPE}$)")
_SUFFIX = re.compile(rf" ({_SCOPE}|(?:on|for) it)$")


def _same_order(scope: str | None, reference: str) -> bool:
    """A pronoun needs an antecedent. Repeated scopes must refer back to it."""
    if not scope:
        return not reference.endswith(" it")
    noun = "order" if "order" in scope else "booking"
    same = rf"(?:for|on|against) (?:it|(?:this|that|the|the same) {noun})"
    return re.fullmatch(same, reference) is not None


def review_only(text: str) -> bool:
    head = _HEAD.match(text)
    return bool(head and head["review"])


def definition_basis(text: str, *, explicit_sum: bool = False) -> str | None:
    """Read one order sum of paid refunds, the proposal and optionally open requests."""
    if "refund" not in text:
        return None
    if _PROJECTED.fullmatch(text) or re.fullmatch(_ADDITION, text):
        return "paid"
    head = _HEAD.match(text)
    if not head:
        return None
    scope = head["scope"] or head["order"] or head["target"] or head["owner"]
    if head["lead"] and scope:
        return None
    scope = scope or head["lead"]
    operands = text[head.end() :].removesuffix(", each once")
    body = _SHARED.sub(" ", operands.removesuffix(" together").removesuffix(" in the total"))
    # "Combine each previous refund with this refund" can ask for one
    # comparison per pair. Require a single stated aggregate for that reading.
    if (
        not explicit_sum
        and (head["combine"] or head["add"] or head["look"])
        and re.search(r"\b(?:each|every) (?!order\b|booking\b)", body)
        and re.search(r" (?:plus|with|to) (?!date\b)", body)
    ):
        return None
    # Compact definitions can share nouns, e.g. "paid, pending and proposed refunds".
    added = _ADD_BOTH.fullmatch(body) if head["add"] else None
    if compact := added or _COMPACT.fullmatch(body):
        if compact["scope"] and not _same_order(scope, compact["scope"]):
            return None
        if scope or compact["scope"]:
            return "pending" if added or compact["open"] else "paid"
        return None
    if head["add"] or head["look"] or head["order"]:
        # "Calculate the booking total" explicitly asks for one sum.
        if head["order"]:
            body = re.sub(rf" to (?={_PAID}|{_PENDING}|{_NOW})", " and ", body, count=1)
        else:
            body = _ADD_TO.sub(" and ", body, count=1)
    # Keep the separators so the last join must affirm addition.
    parts = _JOIN.split(body, maxsplit=2)
    if len(parts) < 3 or parts[-2] == ", ":
        return None
    roles = set()
    for term in parts[::2]:
        if suffix := _SUFFIX.search(term):
            if not _same_order(scope, suffix[1]):
                return None
            scope = scope or suffix[1]
            term = term[: suffix.start()]
        if head["review"] and term == "it":
            term = "this refund"
        if not (operand := _OPERAND.fullmatch(term)) or operand.lastgroup in roles:
            return None
        roles.add(operand.lastgroup)
    if not scope or not {"paid", "proposed"} <= roles:
        return None
    return "pending" if "pending" in roles else "paid"


def pending_definition(text: str) -> bool:
    """Require all three distinct terms of a single order sum, in any order."""
    return definition_basis(text) == "pending"
