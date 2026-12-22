"""Compositional English for the three finance controls. Match every word or abstain."""

import re

from .approval_english import approval_seconds
from .operands import definition_basis, review_only
from .quantities import _MONEY, _cents
from .refund_english import (
    _ADDITION,
    _ARITHMETIC,
    _CEILING,
    _CURRENT,
    _DENY,
    _INCLUDED,
    _OR_MORE,
    _ORDER,
    _OTHER_OPEN,
    _PAID_BACK,
    _PLURAL_PAIR,
    _PLURAL_SUM,
    _PRIOR,
    _REFUSE,
    _SCOPE,
    _SCOPED_BOTH,
    _TOTAL,
    _comparison,
    cap_bound,
    mentions_open,
    original_route,
    pending_cap,
)

# A short reference needs an earlier, fully understood order total.
_WHEN = r"(?:if|when|whenever|once|where|any time|every time|as soon as|in the event that)"
_SUM = (
    rf"(?:{_TOTAL}|the (?:resulting|updated|new) (?:sum of (?:all )?refunds|refund total) {_SCOPE})"
)
_SHORT = r"(?:(?:combined|cumulative|running|projected|new|updated|resulting) )?(?:(?:refund )?total|sum|result)"
_REFERENCE = (
    rf"(?:(?:(?:the|that) same|the|this|that|any such) (?:{_SHORT}|(?:combined|resulting|cumulative) (?:amount|figure)|figure)"
    rf"(?: with (?:this payment|{_CURRENT}))?)"
)
_RESTATED = rf"(?:still )?(?:counting|including) {_OTHER_OPEN}"
_OPEN_REF = rf"{_REFERENCE}(?:, {_RESTATED},| {_RESTATED})"
_DECISION_BASIS = re.compile(
    rf"use (?P<ref>{_REFERENCE}),? (?P<open>{_RESTATED}),? "
    r"(?:to decide whether to (?:escalate|require approval)|for (?:approval|review))"
)
_SHARED_TOTAL = re.compile(
    rf"use (?:one|the same) (?:{_SHORT}|figure) for "
    r"(?:both (?:checks|limits|decisions)|the (?:refund )?(?:cap|limit) and (?:the )?(?:review|approval)(?: decision)?)"
)
_SCOPED_CEILING = re.compile(
    rf"(?:there is (?:a|an) {_CEILING} of|the refund {_CEILING} is|"
    rf"(?:we )?(?:limit refunds to|cap refunds at)) (?P<price>{_MONEY}) (?P<scope>{_SCOPE})"
)
_DENY_IF = re.compile(
    rf"(?:even with approval, )?(?:{_DENY}(?: outright)?|there is no authority to pay) "
    rf"(?:if|when) (?:{_REFERENCE}|the resulting (?:order|booking) total) "
    + _comparison(
        r"(?:(?:would )?(?:exceed|go over)|exceeds|is (?:over|above|greater than))",
        r"(?:reaches(?: or exceeds)?|equals or exceeds|is at least)",
        r"(?:reaches|is|would be)",
    )
)
_LIMIT_SUBJECT = re.compile(
    rf"(?P<verb>(?:keep|cap|limit|never let|do not let|don't let|under no circumstances (?:may|can)|"
    rf"never allow|do not allow|the (?:most|maximum) allowed for|(?:{_DENY}|stop) (?:if|when)) )?"
    rf"(?P<name>it|their (?:combined )?(?:sum|total)|{_REFERENCE}|(?:that|this|the) (?:amount|refund total)) "
)
_LOCAL_CEILING = re.compile(
    rf"(?:the (?:maximum (?:allowed )?|highest permitted ){_SHORT} is|"
    rf"the {_CEILING}(?: (?:for|on) {_REFERENCE})? is|"
    rf"the (?:most|maximum) (?:we|you) (?:can|may) (?:(?:pay|give|send) back|refund) (?:in all|in total|altogether|on that basis) is|"
    rf"(?:we (?:cannot|can't|must not)|never|don't|do not) (?:go (?:over|above|past)|exceed)|"
    rf"allow a {_SHORT} of (?:up to|no more than|at most)) ({_MONEY})"
)
_LOCAL_PAYOUT = re.compile(
    rf"(?:we (?:won't|will not|cannot|can't)|never|do not|don't) (?:refund|pay|pay back|send back) "
    rf"more than ({_MONEY}) (?:in total|in all|altogether)"
)
_LOCAL_DENIAL = re.compile(
    rf"(?:{_REFUSE} (?:totals?|sums?|(?:a|any) {_SHORT}|(?:anything|(?:a|any) refund) that would "
    rf"(?:push|bring|take|put) (?:it|{_REFERENCE})) "
    rf"|allow no {_SHORT} )"
    + _comparison(
        r"(?:to )?(?:above|past|over|(?:greater|more) than)", r"(?:to |of )?at least", "(?:to|of)"
    )
)
_FORBIDDEN_TOTAL = re.compile(
    rf"(?:anything|(?:a|any) {_SHORT}) {_comparison(r'(?:above|past|over|more than)', 'at least', 'of')}"
    r"(?: in total| altogether)? is (?:off limits|not allowed|prohibited|forbidden)"
)


def _limit(instruction: str, *, adjacent: bool) -> str | None:
    """Resolve only the subject of a limit. A bare 'it' must be adjacent to its definition."""
    if adjacent and (
        maximum := _LOCAL_CEILING.fullmatch(instruction) or _LOCAL_PAYOUT.fullmatch(instruction)
    ):
        return "total refunds per order must not exceed " + maximum[1]
    refusal = _DENY_IF.fullmatch(instruction)
    if not refusal and adjacent:
        refusal = (
            _LOCAL_DENIAL.fullmatch(instruction)
            or _FORBIDDEN_TOTAL.fullmatch(instruction)
            or _STOP_AT_SUM.fullmatch(instruction)
            or _STOP_AT_CHANGE.fullmatch(instruction)
            or _REJECT_RESULT.fullmatch(instruction)
        )
    if refusal:
        verb = "must not exceed" if refusal["strict"] else "must be below"
        return f"total refunds per order {verb} " + (refusal["amount"] or refusal["floor"])
    subject = _LIMIT_SUBJECT.match(instruction)
    if not subject or (
        not adjacent
        and (
            subject["name"].startswith("their ")
            or subject["name"] in ("it", "that amount", "this amount", "the amount")
        )
    ):
        return None
    verb = subject["verb"] or ""
    if verb in ("the most allowed for ", "the maximum allowed for "):
        verb = "the limit on "
    if verb in ("stop if ", "stop when "):
        verb = "reject this refund if "
    sentence = verb + "total refunds per order " + instruction[subject.end() :]
    return sentence if cap_bound(sentence) else None


def _scoped_cap(sentence: str, basis: str | None) -> str | None:
    if basis == "pending":
        sentence += ", including all paid refunds, all pending refunds and this request"
        return sentence if pending_cap(sentence) else None
    return sentence if basis == "paid" else None


def defined_cap(parts: list[str]) -> str | None:
    """A complete addition and its immediate limit form one sourced control."""
    if len(parts) != 2 and not (len(parts) == 3 and _SHARED_TOTAL.fullmatch(parts[0])):
        return None
    if (ceiling := _SCOPED_CEILING.fullmatch(parts[-2])) and parts[-1].startswith(
        ("include ", "count ")
    ):
        # A per-order price becomes a refund cap only with a complete sum.
        return _scoped_cap(
            f"total refunds per order must not exceed {ceiling['price']}",
            definition_basis(f"{ceiling['scope']}, {parts[-1]}"),
        )
    if review_only(parts[-2]) or not (sentence := _limit(parts[-1], adjacent=True)):
        return None
    aggregate = re.search(
        r"\b(?:the|that|this) (?:combined|cumulative) (?:amount|total|sum)\b", parts[-1]
    )
    basis = definition_basis(parts[-2], explicit_sum=bool(aggregate))
    return _scoped_cap(sentence, basis)


_LIMIT_LINK = re.compile(
    r"(?:, (?:and |then )?| (?:and|then) )(?=keep |cap |limit |never |do not |don't |"
    r"stop |reject |decline |refuse |deny |it |(?:the|that|this|their) (?:total|sum|result|amount|figure|ceiling|cap|limit) )"
)


def inline_limit(sentence: str) -> str:
    """A conjunction may join a sum to its limit. Require both clauses in full."""
    # Earlier conjunctions can join operands ("and the amount we're about
    # to refund"). Only the last one can introduce the final bound.
    if "refund" in sentence and (links := list(_LIMIT_LINK.finditer(sentence))):
        link = links[-1]
        terms = [sentence[: link.start()], sentence[link.end() :]]
        if limit := defined_cap(terms):
            return limit
    return sentence


def linked_review(basis: str, decision: str) -> str | None:
    """Require an explicit reference, a complete comparison and an approval decision."""
    subject = _DECISION_BASIS.fullmatch(basis)
    if not subject:
        return None
    link = f"if {subject['ref']} {subject['open']} is "
    if decision.startswith(("above ", "over ", "at least ")):
        sentence = link + decision
    elif decision.startswith("at "):
        sentence = link + decision[3:]
    else:
        return None
    try:
        rule, _ = translate(sentence, prior_cap=True)
    except ValueError:
        return None
    return sentence if rule == "REVIEW" else None


_ADDED = (
    rf",? (?:{_INCLUDED}|after (?:{_CURRENT}|this payment|(?:issuing|paying|adding) {_CURRENT})|"
    r"once (?:this|the|the proposed) (?:refund|payment) goes (?:out|through))"
)
_AFTER = rf"(?:{_ADDED})?"
_ABOVE = r"(?:over|above|more than|greater than|higher than|past|beyond|in excess of)"
_REACH = r"(?:at least|at or (?:above|over|beyond)|no less than|equal to or (?:greater|more|higher) than|equal to or above)"
_MOVE = r"(?:(?:would|will) (?:bring|take|push|put|raise|leave|lift)|brings|takes|pushes|puts|raises|leaves|lifts)"
_MOVING = r"(?:bringing|taking|pushing|putting|raising|leaving)"
_REFUND = r"(?:a|this|the|any|each|every) (?:(?:proposed|new|current|pending) )?refund"
_RESULT = (
    rf"(?:{_TOTAL}|the amount (?:already )?{_PAID_BACK} {_SCOPE}"
    rf"|the amount (?:we've|we have|you've|you have) {_PAID_BACK} {_SCOPE}"
    rf"|(?:all |total )?refunds (?:on|for) its (?:order|booking)|all refunds {_SCOPE}"
    rf"|{_ORDER}'s total paid refunds|(?:the )?(?:combined|total|cumulative) (?:amount )?(?:returned|refunded|refunds) (?:on|for) its (?:order|booking)"
    rf"|the total (?:returned|refunded) to the (?:customer|buyer) {_SCOPE})"
)


_EQUALS = r"(?:(?:(?:would|will) )?(?:be|reach|come to|add up to|amount to)|is|are|comes to|adds up to|amounts to|reaches)"
_TOTAL_TEST = _comparison(
    rf"(?:(?:(?:would|will) )?(?:exceed|(?:go|rise|climb) (?:above|over|past|beyond))"
    rf"|exceeds|tops|(?:goes|rises|climbs) (?:above|over|past|beyond)|{_EQUALS} {_ABOVE})",
    rf"(?:(?:(?:would|will) )?(?:reach(?: at least| or exceed| or pass)?|hit(?: or exceed)?|"
    rf"(?:be|total) {_REACH}|equal or exceed)|reaches(?: at least| or exceeds| or passes)?"
    rf"|(?:{_EQUALS}) {_REACH}|equals or exceeds|hits(?: or exceeds)?)",
    _EQUALS,
)
_CHANGE_TEST = _comparison(
    rf"(?:to )?{_ABOVE}",
    rf"(?:to {_REACH}|to or above|to or over|at or above)",
    "(?:to|at)",
)
_STOP_AT_SUM = re.compile(rf"(?:stop|{_DENY}) (?:if|when) (?:that|{_REFERENCE}) {_TOTAL_TEST}")
_REJECT_RESULT = re.compile(
    rf"{_WHEN} (?:the answer|{_REFERENCE}) {_TOTAL_TEST}, (?:then )?{_DENY}"
)
_STOP_AT_CHANGE = re.compile(rf"(?:stop|{_DENY}) (?:if|when) that {_MOVE} us {_CHANGE_TEST}")
_AMOUNT_TEST = _comparison(rf"(?:of )?{_ABOVE}", r"(?:of )?at least", "of")
_ORDER_TEST = _comparison(_ABOVE, _REACH, "")
_CHANGED_TOTAL = (
    rf"(?:{_RESULT}|(?P<ref>{_REFERENCE}|the (?:running )?total {_SCOPE})) {_CHANGE_TEST}{_AFTER}"
)
_EVENT = rf"{_MOVE} {_CHANGED_TOTAL}"
_MODIFIER = rf"(?:(?:that|which) {_MOVE}|{_MOVING}) {_CHANGED_TOTAL}"
_BALANCE = rf"{_ORDER_TEST} (?:refunded (?:overall|in total|in all)|in (?:(?:total|combined|cumulative) )?refunds){_AFTER}"
_LEAVE = rf"(?:that|which) (?:would leave|leaves) {_ORDER} with {_BALANCE}"
_ISSUE = (
    r"(?:issuing|processing|paying(?: out)?|making|allowing|releasing|sending|adding|including)"
)
_PAYMENT = (
    rf"(?:{_ISSUE} )?(?:{_REFUND}|{_CURRENT}|this payment|the (?:new |proposed )?payment|the request|(?P<it>it)|"
    r"the money (?:we're|you're|we are|you are) (?:sending|paying|giving) back)"
)
_ADDING = (
    rf"(?:adding {_CURRENT} to {_PRIOR} {_SCOPE}|(?:you|we) add {_CURRENT} to {_PRIOR} {_SCOPE})"
)
_REFUND_SUM = rf"(?:{_ORDER}'s refunds|(?:all )?refunds {_SCOPE})"
_REJECT = re.compile(rf"(?:{_DENY}|{_REFUSE} (?:it|that (?:refund|request)))")
_AGGREGATE = (
    r"(?:(?:projected|resulting|new|updated) )?"
    r"(?:(?:(?:order|booking) )?refund total|"
    r"(?:total|combined|cumulative|aggregate|running) (?:refunds|refund (?:amount|total|value)))"
)
_LOCAL_SUBJECT = rf"(?:a|any|the|any such) (?P<ref>{_SHORT}|(?:combined|cumulative) amount)"
_THRESHOLD = rf"(?:(?:starting at|from|at(?= {_MONEY} {_OR_MORE})) (?P<floor>{_MONEY})(?: {_OR_MORE})?|(?P<strict>above|over) (?P<amount>{_MONEY}))"
_TRIGGERS = (
    rf"{_WHEN} (?:{_SUM}|(?P<ref>{_OPEN_REF}|{_REFERENCE}|those (?:refunds|amounts) together)) {_TOTAL_TEST}{_AFTER}",
    rf"{_WHEN} (?:the {_AGGREGATE} {_SCOPE}|(?P<ref>{_REFERENCE}) {_INCLUDED}) {_TOTAL_TEST}{_AFTER}",
    rf"{_WHEN} (?:the )?(?:amount (?:refunded|paid back)|refund total|total refunded) {_SCOPE}, {_CURRENT} included, {_TOTAL_TEST}",
    rf"{_WHEN} (?:we|you)(?:'ll| will) have {_PAID_BACK} {_ORDER_TEST} {_SCOPE}{_ADDED}",
    rf"{_WHEN} (?P<ref>that) {_MOVE} us {_CHANGE_TEST}",
    rf"should (?:{_SUM}|(?P<ref>{_REFERENCE})) {_TOTAL_TEST}{_AFTER}",
    rf"{_WHEN} (?P<demonstrative>this|that) {_MOVE} {_ORDER} {_BALANCE}",
    rf"{_WHEN} (?P<demonstrative>this) (?:would|will) (?:bring|take|push|put) {_RESULT} {_CHANGE_TEST}{_AFTER}",
    rf"{_WHEN} {_SCOPE},? (?:the )?{_AGGREGATE} {_TOTAL_TEST}{_AFTER}",
    rf"{_WHEN} {_ORDER} (?:would|will) (?:have|end up with|be) {_BALANCE}",
    rf"for {_ORDER} (?:where|on which) {_PAYMENT} {_MOVE} (?:the )?{_AGGREGATE} {_CHANGE_TEST}{_AFTER}",
    rf"{_WHEN} {_ORDER_TEST} (?:would (?:be|have been)|will (?:be|have been)|is) (?:refunded|paid back) (?:in total {_SCOPE}|{_SCOPE} in total){_AFTER}",
    rf"(?:from|starting at) {_LOCAL_SUBJECT} of (?P<amount>{_MONEY})",
    rf"(?:from|starting at) (?:an order|a booking) refund total of (?P<amount>{_MONEY})(?: upwards?| onwards?)?",
    rf"(?:at|for|with) (?:an? |the )?(?:resulting |projected )?(?:order|booking) refund total {_AMOUNT_TEST}{_AFTER}",
    rf"for {_ORDER} (?:where|on which) (?:{_PLURAL_PAIR}|{_ARITHMETIC}) {_TOTAL_TEST}",
    rf"{_WHEN} {_ORDER}'s (?:past|earlier|previous|prior) refunds and (?:{_CURRENT}|the new amount) together {_TOTAL_TEST}",
    rf"{_THRESHOLD} (?:on|in) (?:that|this) (?:same )?(?P<ref>calculation|total|sum)",
    rf"(?:starting at|from) a (?P<ref>combined|cumulative) (?P<floor>{_MONEY})",
    rf"at a (?P<ref>combined|cumulative) (?P<floor>{_MONEY}) {_OR_MORE}(?: {_SCOPE})?",
    rf"{_WHEN} {_REFUND_SUM} {_INCLUDED} {_TOTAL_TEST}",
    rf"{_WHEN} the (?:amount refunded|running total) {_SCOPE} {_TOTAL_TEST}{_ADDED}",
    rf"{_WHEN} the (?:updated|resulting|new) refund total on (?P<it>its) order {_TOTAL_TEST}{_AFTER}",
    rf"{_WHEN} {_PAYMENT} {_EVENT}",
    rf"{_WHEN} {_PAYMENT} {_MOVE} {_ORDER} {_BALANCE}",
    rf"{_WHEN} {_PAYMENT} (?:would mean|means) (?:that )?{_SUM} {_TOTAL_TEST}",
    rf"{_WHEN} {_PAYMENT} (?:would make|makes) {_RESULT} {_ORDER_TEST}",
    rf"{_WHEN} {_PAYMENT} (?:would leave|leaves) {_ORDER} with {_BALANCE}",
    rf"{_WHEN} {_REFUND_SUM} (?:would )?(?:add up to|amount to|come to|total) {_ORDER_TEST}{_AFTER}",
    # The explicit addition supplies a local antecedent even without a prior cap.
    rf"{_WHEN} adding (?:{_CURRENT}|a refund) to {_PRIOR} {_SCOPE} {_MOVE} (?:the|that) {_SHORT} {_CHANGE_TEST}",
    rf"{_ADDITION} and,? {_WHEN} (?:the|that) {_SHORT} {_TOTAL_TEST}",
    rf"{_ADDITION} and {_THRESHOLD}(?=, )",
    (
        rf"{_ADDITION} and (?:at (?P<floor>{_MONEY}) {_OR_MORE}|(?P<strict>above|over) (?P<amount>{_MONEY}))"
        rf" in (?:total|combined|cumulative) refunds"
    ),
    rf"{_WHEN} adding {_CURRENT} to {_PRIOR} {_SCOPE} (?:gives|yields) (?:a|the) {_SHORT} {_AMOUNT_TEST}",
    rf"{_WHEN} adding {_CURRENT} to (?:{_PRIOR}|all the others already paid) {_SCOPE} (?:gives(?: us)?|yields) {_ORDER_TEST}",
    rf"{_WHEN} {_PLURAL_SUM} (?:would )?(?:total|add up to|amount to|come to) {_ORDER_TEST}",
    rf"{_WHEN} {_ADDING}, (?:the|that) {_SHORT} {_TOTAL_TEST}",
    rf"(?:for|to (?:issue|pay|process)|before(?: {_ISSUE})?|(?:when|whenever) {_ISSUE}) {_REFUND} {_MODIFIER}",
    rf"for {_REFUND} (?:that|which) (?:would leave|leaves) {_ORDER} with (?:total|cumulative|combined) refunds {_AMOUNT_TEST}",
    rf"for {_REFUND} (?:that|which) (?:would result|results) in a {_AGGREGATE} {_AMOUNT_TEST} {_SCOPE}",
    rf"for {_REFUND} {_LEAVE}",
    rf"(?:{_WHEN} {_ORDER}|for {_ORDER} that) (?:would|will) have {_BALANCE}",
    rf"(?:{_WHEN} {_ORDER}|for {_ORDER} that) (?:would|will) reach or exceed (?P<amount>{_MONEY}) in (?:total|combined|cumulative) refunds with (?:this payment|{_CURRENT})",
    rf"{_WHEN} {_ORDER} would have {_ORDER_TEST} refunded{_ADDED}",
    rf"{_WHEN} (?:paying|issuing) (?P<it>it) would leave {_ORDER_TEST} in refunds {_SCOPE}",
    (
        rf"(?:at|for) (?:a )?{_AGGREGATE} "
        rf"{_AMOUNT_TEST} {_SCOPE}{_AFTER}"
    ),
    rf"for (?:a )?(?:combined|cumulative) amount {_AMOUNT_TEST}, (?:including|counting) {_SCOPED_BOTH}",
    rf"(?:at|for|with) {_LOCAL_SUBJECT} {_AMOUNT_TEST}{_AFTER}",
    rf"(?:at|for) (?P<ref>{_SHORT}|(?:combined|cumulative) amount) {_AMOUNT_TEST}{_AFTER}",
    rf"(?:at|for) (?:a )?{_AGGREGATE} {_SCOPE} {_AMOUNT_TEST}{_AFTER}",
    rf"{_THRESHOLD} in (?:total|combined|cumulative|aggregate) refunds {_SCOPE}{_AFTER}",
    rf"{_THRESHOLD} (?P<ref>in (?:total|combined|cumulative|aggregate) refunds){_AFTER}",
    rf"(?P<strict>{_ABOVE}) a (?:combined|cumulative|total) (?P<amount>{_MONEY}) refunded {_SCOPE}{_AFTER}",
    rf"{_THRESHOLD} in refunds {_SCOPE}{_ADDED}",
    # The bare reference is a prefix of "in total refunds on the order".
    # Give the complete scope above priority, including before a cap.
    rf"(?:for anything )?{_THRESHOLD} (?P<ref>in total|altogether|in all)",
)
# The subject of "requires" is itself the threshold. Its object must still
# describe a complete approval. No words between the threshold and verb are skipped.
_SUBJECTS = (
    rf"{_ADDITION} and (?:anything|(?:a|the|any) {_SHORT}) {_AMOUNT_TEST}",
    rf"a (?P<ref>combined|cumulative) amount {_AMOUNT_TEST} (?:on|for) (?:that|this) (?:order|booking)",
    rf"(?:an order|a booking) total {_AMOUNT_TEST} in refunds",
    rf"{_ORDER} reaching or exceeding (?P<amount>{_MONEY}) in (?:total|combined|cumulative) refunds",
    rf"(?:{_REFUND}|anything) {_MODIFIER}",
    rf"{_REFUND} {_LEAVE}",
    rf"{_ORDER} with {_ORDER_TEST} refunded{_ADDED}",
    rf"a {_SHORT} {_AMOUNT_TEST} in refunds {_SCOPE}{_AFTER}",
    rf"a {_SHORT} {_AMOUNT_TEST} {_SCOPE}, (?:including|counting) (?:both )?{_PLURAL_PAIR}",
    rf"(?:a |the )?{_AGGREGATE} {_SCOPE} {_AMOUNT_TEST}{_AFTER}",
    rf"(?:a |the )?{_AGGREGATE} {_AMOUNT_TEST} {_SCOPE}{_AFTER}",
    rf"{_ORDER_TEST} in (?:total|combined|cumulative) refunds {_SCOPE}{_AFTER}",
    rf"{_LOCAL_SUBJECT} {_AMOUNT_TEST}{_AFTER}",
    rf"at (?P<floor>{_MONEY}) {_OR_MORE}, (?P<ref>{_REFERENCE})",
)
_WITHOUT = (
    rf"(?:do not|don't|never) (?:pay(?: out)?|issue|release|process) {_REFUND} {_MODIFIER} without "
)

PAID_ADDITION = "add this refund to prior refunds on the order and "
_LOCAL_TRIGGER = re.compile(
    rf"^(?P<when>{_WHEN}) (?:it|(?:that|this|the) amount) (?={_TOTAL_TEST}(?:, | ))"
)
_QUESTION = re.compile(
    r"(?P<modal>would|will|does|do|is|are) (?P<body>[^?]+)\? (?:if (?:so|yes)|then),? (?P<action>[^?]+)"
)
_QUESTION_SUBJECT = re.compile(
    rf"(?P<subject>{_SUM}|{_REFERENCE}|{_ORDER}|(?:{_ISSUE} )?(?:{_REFUND}|{_CURRENT})|this) (?P<rest>.+)"
)


def _question_condition(question: re.Match) -> str | None:
    """Restore declarative word order. Check the result as an ordinary condition."""
    subject = _QUESTION_SUBJECT.fullmatch(question["body"])
    if not subject:
        return None
    noun, rest = subject["subject"], subject["rest"]
    if noun == "this" and not re.search(r"\brefund\b", question["action"]):
        return None
    modal = question["modal"]
    if modal in ("do", "does"):
        # Keep the verb in its original slot. "Does ... exceed" and
        # "would ... exceed" ask the same question about this payout.
        modal = "would"
    return f"if {noun} {modal} {rest}, {question['action']}"


def review_after_sum(definition: str, decision: str) -> str:
    """Keep an explicit paid-only marker for the shared projection check."""
    # Bare "it" needs a sum as its grammatical subject. After "add this
    # refund to ..." it could still refer to the individual refund.
    if definition.startswith("the "):
        decision = _LOCAL_TRIGGER.sub(r"\g<when> that total ", decision)
    return PAID_ADDITION + decision


def _split_review(sentence: str) -> tuple[re.Match, str] | None:
    # "Never issue ... without approval" is a requirement, not a hard cap.
    if match := re.match(_WITHOUT, sentence):
        return match, "require " + sentence[match.end() :]
    # A question alone does not impose a rule. The affirmative branch must
    # supply a complete action and the question must express a total change.
    if (question := _QUESTION.fullmatch(sentence)) and not (
        sentence := _question_condition(question)
    ):
        return None
    for pattern in _TRIGGERS:
        match = re.match(pattern, sentence)
        if match and (separator := re.match(r"(?: ?[,:] | )(?:then )?", sentence[match.end() :])):
            return match, sentence[match.end() + separator.end() :]
    for pattern in _SUBJECTS:
        match = re.match(pattern, sentence)
        if match:
            tail = sentence[match.end() :]
            if verb := re.match(
                r",? (?:requires?|needs?|calls? for|triggers a requirement for) ", tail
            ):
                return match, "require " + tail[verb.end() :]
            # "Means a person must ..." has its own obligation. Never upgrade
            # a statement of practice ("usually approves") to a requirement.
            if verb := re.match(r" means? (?:that )?", tail):
                return match, tail[verb.end() :]
    # The condition may interrupt the obligation. Rejoin the two parts and
    # require the approval parser to consume them both, including any tail.
    for split in re.finditer(rf",? (?=(?:{_WHEN}|from|starting at) )", sentence):
        # "Only if" limits when review is permitted. It does not require
        # review when the condition holds.
        if sentence[: split.start()].endswith(" only"):
            continue
        for pattern in _TRIGGERS:
            if match := re.compile(pattern).match(sentence, split.end()):
                tail = sentence[match.end() :]
                if not tail or tail.startswith(", and "):
                    return match, sentence[: split.start()] + tail
    return None


def _conditional(sentence: str, prior_cap: bool) -> tuple[str, dict] | None:
    """Read the same projected total whether the consequence is denial or review."""
    parts = None
    if sentence.startswith(PAID_ADDITION):
        # Apply the same comparisons and reversed word order as a reference
        # to an earlier limit. A fresh subject cannot replace the stated sum.
        decision = sentence[len(PAID_ADDITION) :]
        if mentions_open(decision):
            raise ValueError("A paid-only calculation cannot also count other open refunds.")
        local = _split_review(decision)
        if local and local[0].groupdict().get("ref"):
            parts = local
            sentence = decision
            prior_cap = True
    if not parts:
        parts = _split_review(sentence)
    if not parts:
        if re.match(rf"(?:{_WHEN}|at|for) ", sentence):
            raise ValueError(
                "unsupported condition. State the resulting refund total per order and whether "
                "review starts above the amount or at that amount."
            )
        return None
    match, action = parts
    if match.groupdict().get("ref") and not prior_cap:
        raise ValueError("Name the order's refund total or define it first in the order limit.")
    if match.groupdict().get("it") and not re.search(r"\brefund\b", sentence[: match.start()]):
        raise ValueError("Name the refund that changes the order total.")
    fields = match.groupdict()
    if fields.get("demonstrative") and (
        not re.search(r"\brefund\b", action)
        or (fields["demonstrative"] == "that" and not prior_cap)
    ):
        raise ValueError("Name the refund that changes the order total.")
    cents = _cents(fields.get("floor") or fields["amount"])
    free = _bound(cents, bool(fields.get("strict")))
    if _REJECT.fullmatch(action):
        return "CAP", free
    if not action or (seconds := approval_seconds(action.removeprefix("please "))) is None:
        raise ValueError(
            "unsupported condition. State a mandatory, single-use human approval for "
            "this exact refund and how old it may be at payment. See docs/language.md."
        )
    approval = {
        "op": "fresh",
        "field": "approval_age",
        "ttl_seconds": seconds,
        "issuer": "human",
        "single_use": True,
        "bind": ["agent", "order", "request_id", "amount_cents", "destination"],
    }
    return "REVIEW", {"op": "or", "args": [free, approval]}


def translate(
    sentence: str, *, prior_cap: bool = False, prior_review: bool = False
) -> tuple[str, dict]:
    """Emit the existing typed predicates. Never infer omitted approval constraints."""
    # An initial condition introduces either a denial or a requirement.
    # The route has no monetary amount. Avoid building unrelated grammars.
    if re.match(rf"{_WHEN} ", sentence) and (rule := _conditional(sentence, prior_cap)):
        return rule
    if not re.search(_MONEY, sentence) and original_route(sentence):
        return "ROUTE", {"op": "eq", "field": "original", "value": True}
    if (cap := pending_cap(sentence) or cap_bound(sentence)) is not None:
        return "CAP", _bound(*cap)
    if prior_review and (resolved := _limit(sentence, adjacent=False)):
        return "CAP", _bound(*cap_bound(resolved))
    if rule := _conditional(sentence, prior_cap):
        return rule
    raise ValueError(
        "unrecognized refund clause. Specify a cumulative limit per order, an approval "
        "condition or the original payment method. The entire draft was rejected."
    )


def _bound(cents: int, inclusive: bool) -> dict:
    return {"op": "lte" if inclusive else "lt", "field": "projected_cents", "value": cents}
