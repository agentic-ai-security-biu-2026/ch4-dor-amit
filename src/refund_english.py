"""Complete phrases for the amount refunded on one order and the payment destination."""

import re

from .quantities import _MONEY, _cents

_ORDER = (
    r"(?:an order|a booking(?: order)?|(?:a (?:single|given|particular)|any one|the (?:same|whole|entire)|"
    r"(?:any|each|every|the|one|this|that)(?: single)?) (?:order|booking)|"
    r"the (?:order|booking) in question)"
)
_SCOPE = rf"(?:per (?:order|booking)|(?:on|for|against|of|across) {_ORDER})"
_ISSUING = r"(?:we are|you are|we're|you're)"
_REQUESTED = r"(?:requested|proposed|sought|claimed)"
_CURRENT = (
    r"(?:this (?:one|refund request|refund|request|payout)|"
    r"(?:the|this) (?:proposed|new|current|pending|present|requested) (?:refund request|refund|request|amount)|"
    r"the (?:new|current|proposed) one|"
    r"the (?:amount|value) (?:of|in) (?:this|the (?:current|proposed|new)) (?:refund|request)|"
    rf"(?:the amount|what) {_ISSUING} about to (?:refund|pay back|send back)|"
    r"the amount (?:we|you) (?:intend to|plan to) (?:refund|pay back)|"
    r"today's (?:proposed|requested) refund|"
    r"the (?:one|refund|amount) (?:in hand|at hand|in question|in front of (?:you|us)|"
    rf"(?:now )?under (?:review|consideration)|(?:now )?(?:being )?{_REQUESTED}(?: now)?|"
    r"(?:now )?being (?:paid|issued|processed|considered)|"
    rf"{_ISSUING} (?:(?:making|paying|issuing|processing|sending|refunding|deciding on)(?: now)?|about to (?:issue|pay|refund|send|return)))|"
    rf"what (?:{_ISSUING} (?:refunding|requesting) now|is being {_REQUESTED} now)|"
    r"the amount (?:(?:being )?going out now|to be (?:paid|refunded)))"
)
_PAID_BACK = r"(?:refunded|returned|paid back|credited back|sent back|given back)"
_EARLIER = r"(?:past|earlier|prior|previous)"
_ISSUED = r"(?:made|paid(?: out)?|issued|processed|disbursed|sent)"
_HAVE = r"(?:we|you)(?: have|'ve)?"
_TO_DATE = r"(?:so far|to date|already|up to now)"
# "Each earlier refund plus this refund" sets a limit on each pair. It
# cannot be used as the balance of a booking with several prior refunds.
_PRIOR = (
    rf"(?:(?:all |any )?(?:the )?{_EARLIER} (?:refunds(?: {_ISSUED})?|refund (?:payments|payouts))|"
    r"the full amount already refunded|"
    r"(?:all |the )?(?:already|previously) paid refunds|"
    rf"(?:all (?:the )?|the |any )?refunds (?:(?:{_HAVE} )?(?:already|previously) {_ISSUED}|"
    rf"(?:{_HAVE} )?{_ISSUED} {_TO_DATE}|so far|to date|up to now|(?:we|you)(?: have|'ve) {_ISSUED})|"
    rf"(?:everything|anything|the money|(?:the )?amounts?|(?:all|any) amounts) (?:(?:already|previously) {_PAID_BACK}|{_PAID_BACK} {_TO_DATE})|"
    rf"(?:what|everything|(?:all|any) money|all the money|(?:all |any )?(?:the )?amounts?) {_HAVE} (?:(?:already|previously) {_PAID_BACK}|{_PAID_BACK} {_TO_DATE})|"
    rf"all {_EARLIER} amounts {_HAVE} {_PAID_BACK}|"
    r"everything refunded before (?:it|this request)|"
    rf"what(?: has|'s) (?:already been|been(?: already)?) {_PAID_BACK}|"
    r"what (?:has|was) already refunded)"
)
_EACH_PRIOR = (
    rf"(?:each|every) (?:{_EARLIER} refund|refund (?:{_HAVE} )?(?:(?:already|previously) {_ISSUED}|"
    rf"{_ISSUED} {_TO_DATE})|amount (?:already|previously) {_PAID_BACK})"
)
_COLLECTED = rf"(?:{_PRIOR}|{_EACH_PRIOR})"
_AND = r"(?:and|as well as)"
_BOTH = rf"(?:{_COLLECTED} {_AND} {_CURRENT}|{_CURRENT} {_AND} {_COLLECTED})"
_SCOPED_PRIOR = rf"(?:{_PRIOR} {_SCOPE}|{_ORDER}'s {_PRIOR})"
_SCOPED_BOTH = rf"(?:{_BOTH} {_SCOPE}|(?:{_SCOPED_PRIOR}|{_EACH_PRIOR} {_SCOPE}) {_AND} {_CURRENT})"
_PLURAL_PAIR = rf"(?:{_PRIOR} {_AND} {_CURRENT}|{_CURRENT} {_AND} {_PRIOR})"
_PLURAL_SUM = rf"(?:{_PLURAL_PAIR} {_SCOPE}|{_SCOPED_PRIOR} {_AND} {_CURRENT})"
# A sum must include the pending request. A statement about refund history
# alone cannot supply a projected amount, even if it names the same order.
_PLUS = r"(?:plus|combined with|together with|along with|added to)"
_SUM_OF = r"(?:the )?(?:(?:combined |running )?total|sum|(?:combined|total) (?:amount|value)) of"
_INCOMING = r"(?:proposed|current|new|requested)"
_SHARED_NOUN = (
    rf"(?:(?:all|the) )?(?:{_EARLIER} and {_INCOMING}|{_INCOMING} and {_EARLIER}) refunds"
)
_ARITHMETIC = (
    rf"(?:{_CURRENT} {_PLUS} {_PRIOR}|{_PRIOR} {_PLUS} {_CURRENT}|"
    rf"{_SUM_OF} (?:{_BOTH}|{_SHARED_NOUN}))"
)
_AGGREGATE = r"(?:total|combined|cumulative|aggregate|overall)"
_SUM = (
    rf"(?:{_AGGREGATE} refunds|(?:combined|cumulative|aggregate|overall) refund amount|"
    r"(?:(?:cumulative|combined|running|aggregate|projected|new|updated|resulting) )?"
    r"(?:refund total|refunded total|total refunded|total refund(?:ed)? amount)|"
    r"(?:aggregate|total|cumulative) refunded|running sum of (?:all )?refunds|"
    rf"(?:(?:{_AGGREGATE}|full) amount|sum|total) {_PAID_BACK}|"
    r"running amount refunded|(?:sum|total(?: amount)?) (?:we|you) (?:give back|return|refund|pay back|send back)|"
    r"(?:sum|(?:running |combined |cumulative |projected )?total|"
    r"(?:combined|total|cumulative|aggregate) (?:value|amount)) of (?:all )?refunds)"
)
# "This payment" can clarify a complete total. An unspecified payment cannot
# itself serve as the proposed refund in arithmetic with prior refunds.
_MENTION = (
    rf"(?:{_CURRENT}|this payment|the {_INCOMING} (?:payment|one)|what {_ISSUING} about to pay)"
)
_COUNTS = rf"(?:including|counting) {_MENTION}"
_INCLUDED = (
    rf"(?:{_COUNTS}|(?:including|counting) (?:both )?{_BOTH}(?: together)?|(?:(?:even )?with )?{_MENTION} included|"
    rf"(?:once|after) (?:we|you) (?:count|include|add) {_CURRENT}|"
    rf"(?:once|after) {_CURRENT} (?:is|has been) (?:counted|added|included)|"
    rf"after (?:(?:adding|issuing|paying) )?{_MENTION})"
)
_PAST_INCLUDED = (
    rf"(?:including|counting) {_PRIOR}(?: (?:on|for) (?:that|the same|this) (?:order|booking))?"
)
# A bare "refund on an order" could refer to one instalment. Require the sum.
_IN_TOTAL = r"(?:in total|in all|altogether|overall|in aggregate|collectively|combined|all told)"
_COMBINED = rf"(?: (?:{_IN_TOTAL}|(?:taken |added |put )?together|as a whole)|, (?:taken together|combined|collectively),)"
_LOCAL_TOTAL = rf"(?:(?:the )?{_SUM}|(?:all (?:the )?)?refunds{_COMBINED}|{_ARITHMETIC}|{_PLURAL_PAIR}{_COMBINED})"
_INCLUDING = rf"(?:, {_INCLUDED},| {_INCLUDED})?"
_REFUND_GROUP = rf"(?:{_ORDER}'s refunds|(?:all |the )?refunds {_SCOPE})"
_TOTAL = (
    rf"(?:the (?:resulting |combined |new )?(?:order|booking) total for refunds|"
    rf"{_REFUND_GROUP}(?:, {_COUNTS},| {_COUNTS})|"
    rf"(?:{_LOCAL_TOTAL} {_SCOPE}|{_ORDER}'s (?:{_SUM}|refunds{_COMBINED})|"
    rf"(?:the )?per-(?:order|booking) {_SUM}|(?:all (?:the )?)?refunds {_SCOPE}{_COMBINED}|"
    rf"{_SCOPED_PRIOR} {_PLUS} {_CURRENT}|{_SUM_OF} {_COLLECTED} {_SCOPE} and {_CURRENT}|"
    rf"(?:the )?(?:order|booking) (?:refund total|total refunded|total refund amount)|"
    rf"{_PLURAL_SUM}{_COMBINED}|"
    rf"(?:the )?{_SHARED_NOUN} {_SCOPE}{_COMBINED}|"
    rf"the pending and {_EARLIER} refunds {_SCOPE} together){_INCLUDING})"
)
_NEGATIVE = r"(?:(?:may|must|can|shall) (?:not|never)|cannot|can't|mustn't)(?: ever)?"
_UPPER = r"(?:no more than|at most|at or (?:below|under)|capped at|limited to|no (?:higher|greater) than)"
_ADD_UP = r"(?:add up to|total|come to|amount to)"
_GO_OVER = (
    r"(?:exceed|(?:go|rise|climb) (?:over|above|past|beyond)|"
    rf"(?:be|{_ADD_UP}) (?:(?:more|greater|higher) than|over|above|in excess of))"
)
_REACH = r"(?:reach(?: or exceed)?|hit(?: or exceed)?|equal or exceed|be (?:at least|at or (?:above|over)))"
_MUST = r"(?:must|shall|has to|have to)(?: always)?"
_AT_MOST = (
    rf"(?:{_NEGATIVE} {_GO_OVER}|(?:{_MUST} (?:be|stay|remain)|is|are) {_UPPER}|"
    rf"{_MUST} (?:stay|remain) within|(?:may|can) be (?:at most|no more than|no higher than)|"
    rf"(?:{_MUST}|may|can) {_ADD_UP} (?:at most|no more than|up to))"
)
_BELOW = r"(?:strictly )?(?:less than|under|below)"
_STRICT = (
    rf"(?:{_MUST} (?:(?:be|stay|remain|{_ADD_UP}) {_BELOW}|fall short of)|"
    rf"{_NEGATIVE} {_REACH})"
)
_AGENT = r"(?:agents|we|you)"
_PAY_BACK = r"(?:refund|return|pay back|give back|send back)"
_PERMIT = r"(?:at most|no more than|up to(?: and including)?|a maximum of)"
_NEVER_MAY = r"under no circumstances (?:may|can)"
_PROHIBIT = rf"(?:{_AGENT} {_NEGATIVE}|do not|don't|never|no one (?:may|can)|{_NEVER_MAY} {_AGENT})"
_DONT_PAY = rf"{_PROHIBIT} {_PAY_BACK}"
_CAN_PAY = rf"(?:{_AGENT} (?:may|can) )?{_PAY_BACK}"
_REFUND = rf"(?:{_CAN_PAY} {_PERMIT}|{_DONT_PAY} more than)"
_ACROSS = r"across all (?:(?:partial )?refunds|requests|instalments|installments|claims|returns)"
_TOGETHER = rf"(?:{_IN_TOTAL}|{_ACROSS})"
_SHARED = (
    r"(?:across all (?:its )?refunds(?: combined)?|for all (?:its )?refunds combined|"
    r"shared (?:by|across|among) all (?:its )?refunds(?: (?:on|for) it)?)"
)
_BALANCE = (
    rf"(?:{_TOGETHER} {_SCOPE}|{_SCOPE} {_TOGETHER}|"
    rf"{_SCOPE}, counting all (?:refunds|instalments|installments) together)"
)
_MAXIMUM = rf"the (?:most|maximum) {_AGENT} (?:(?:may|can) |ever ){_PAY_BACK}"
_CEILING = r"(?:(?:absolute|hard|firm) )?(?:cap|limit|ceiling|maximum|upper limit)"
_REFUND_LIMIT = rf"(?:refund {_CEILING}|maximum (?:refundable amount|amount refundable))"
_NOUN_LIMIT = (
    rf"(?:the (?:maximum|highest permitted) {_AGGREGATE} "
    rf"(?:amount refundable|refund amount|refunds|refund) {_SCOPE} is|"
    rf"the {_AGGREGATE} refund {_CEILING} {_SCOPE} is|"
    rf"the {_CEILING} (?:on|for) {_TOTAL} is|"
    rf"{_TOTAL} (?:has|have) (?:a|an) {_CEILING} of|"
    rf"{_ORDER} (?:carries|has) (?:a|an) {_AGGREGATE} refund {_CEILING} of)"
)
_NEGATED = rf"(?:never let (?:all )?refunds {_SCOPE}|no combination of refunds {_SCOPE} may)"
_ACCUMULATE = rf"(?:all )?refunds {_SCOPE}(?: together| combined)?"
_ALLOW = rf"(?:we )?allow {_PERMIT}"
# Standalone "the total" is meaningful only after explicitly adding the pending
# refund to previous refunds for the same order.
_ADD = (
    rf"(?:add {_CURRENT} to {_PRIOR}|count {_CURRENT} (?:together |along )?with {_COLLECTED}|"
    rf"add (?:this|the {_INCOMING}) refund to what(?:'s| has) already (?:gone out|been paid out))"
)
_INCLUDE_PAIR = (
    rf"(?:include|count) (?:{_SCOPED_BOTH}|"
    rf"{_SCOPED_PRIOR} (?:together |along )?with {_CURRENT}|"
    rf"{_CURRENT} (?:together |along )?with {_COLLECTED} {_SCOPE})(?: together)?"
)
_ADDITION = (
    rf"(?:{_ADD} {_SCOPE}|{_SCOPE},? {_ADD}|{_INCLUDE_PAIR}|"
    rf"(?:take|start with|look up|find) {_SCOPED_PRIOR},? (?:and|then) add {_CURRENT}|"
    rf"add {_SCOPED_PRIOR} to {_CURRENT}|"
    rf"(?:add up|combine) {_SCOPED_BOTH}|"
    rf"before (?:sending|issuing|paying) a refund, add it to (?:{_PRIOR}|all earlier ones) {_SCOPE})"
)
_RESULT = r"(?:the|a|any|that) (?:resulting |combined |new |updated )?(?:sum|total|result)"
_REFUSE = r"(?:(?:(?:you|we) must )?(?:reject|decline|refuse|block|deny)|(?:never|do not|don't) (?:issue|pay|allow|process|send|release))"
_REQUEST = r"(?:a|any|the|this) (?:(?:proposed|current|new) )?(?:refund|request|payment)"
_DENY = rf"(?:{_REFUSE} {_REQUEST}|(?:never|do not|don't) (?:pay(?: out)?|refund|make (?:the|this) payment))"
_MOVE = r"(?:bring|take|push|put|raise)"
_NEVER = r"(?:(?:never|do not|don't) let|(?:we|you) (?:must not|cannot) let)"
_BLOCK_MOVE = (
    rf"(?:{_REFUSE} {_REQUEST} that would|{_DENY} if it would|{_NEVER} {_REQUEST}) {_MOVE}"
)
# Refusing a request which *exceeds* a boundary still permits equality.
# Refusing one which *reaches* the boundary excludes equality.
_MOVEMENT = (
    rf"(?:{_BLOCK_MOVE} "
    rf"(?:{_TOTAL}|(?:the )?{_SUM} (?:for|on) its order)|"
    rf"{_ADDITION} and {_REFUSE} (?:anything|{_REQUEST}) that would {_MOVE} {_RESULT})"
)
_PROJECTED = (
    rf"(?:{_DENY} (?:if|when) {_TOTAL}|"
    rf"{_ADDITION} and (?:(?:{_DENY}|{_REFUSE} it|stop) (?:if|when)) {_RESULT})"
)
_MORE = r"(?:over|above|past|(?:more|greater) than)"
_OR_MORE = r"or (?:more|above|higher|greater|over|upwards?)"
_INSTALMENTS = rf"(?:{_ACCUMULATE}(?:, taken together,)?|{_ORDER}'s refunds|{_PLURAL_SUM}|{_SCOPE},? (?:{_PLURAL_PAIR}|(?:all )?refunds))"
_COLLECTIVE = (
    rf"(?:{_INSTALMENTS} {_NEGATIVE}|(?:{_NEVER_MAY}|{_NEVER}) {_INSTALMENTS}|"
    rf"(?:never|do not) allow {_INSTALMENTS} to) {_ADD_UP}"
)
_ENSURE_SUM = rf"(?:make sure|ensure) (?:that )?{_INSTALMENTS} {_ADD_UP}"


def _comparison(above: str, inclusive: str, lead: str) -> str:
    """A strict trigger leaves equality below a denial or review threshold."""
    prefix = f"{lead} " if lead else ""
    return (
        rf"(?:{prefix}(?P<floor>{_MONEY}) {_OR_MORE}"
        rf"|(?:(?P<strict>{above})|{inclusive}) (?P<amount>{_MONEY}))"
    )


def _denial(subject: str, over: str, reaches: str, lead: str) -> str:
    return rf"{subject} {_comparison(over, reaches, lead)}"


_DENIALS = (
    _denial(rf"{_BLOCK_MOVE} {_ORDER}", rf"(?:to )?{_MORE}", r"to at least", "to")
    + rf" in {_AGGREGATE} refunds",
    _denial(_MOVEMENT, rf"(?:to )?{_MORE}", r"to at least", r"(?:to|at)"),
    _denial(
        _PROJECTED,
        rf"(?:would (?:exceed|be {_MORE})|exceeds|is {_MORE})",
        r"(?:would (?:reach(?: or exceed)?|be at least)|reaches|is at least)",
        r"(?:would be|is)",
    ),
    _denial(
        rf"{_REFUSE} {_REQUEST} (?:if|when) adding (?:it|{_CURRENT}) to {_SCOPED_PRIOR} "
        rf"(?:gives|yields|would give|would yield)(?: {_RESULT}(?: of)?)?",
        _MORE,
        "at least",
        "",
    ),
    _denial(rf"{_ADDITION} and {_REFUSE} {_RESULT}", _MORE, r"(?:of )?at least", "of"),
    rf"{_COLLECTIVE} {_comparison(_MORE, 'at least', '')}(?: in total)?",
)

# A sum identifies its own order, has an explicit scope at either end of
# the clause, or refers to the result of an immediately preceding addition.
_COMMAND = (
    rf"(?:(?:please )?(?:(?P<keep>keep)|(?P<cap>limit|cap)|(?P<never>{_NEVER}|{_NEVER_MAY})) )?"
)
_SUBJECTS = (
    rf"{_COMMAND}{_TOTAL} ",
    rf"{_SCOPE},? {_COMMAND}{_LOCAL_TOTAL}{_INCLUDING} ",
    rf"{_ADDITION},? (?:and|then) {_COMMAND}{_RESULT} ",
    rf"after adding {_CURRENT} to {_PRIOR} {_SCOPE}, {_COMMAND}{_RESULT} ",
)
# Plural subjects need a summing verb. "Refunds must not exceed" could cap
# each one independently, while "refunds must add up to" defines one balance.
_GROUP = re.compile(
    rf"{_INSTALMENTS} "
    rf"(?:(?:{_MUST}|may|can) {_ADD_UP} (?P<upper>at most|no more than|up to)|"
    rf"{_MUST} {_ADD_UP} {_BELOW}) (?P<amount>{_MONEY})"
)
_LOCAL_LIMIT = (
    rf"{_ADDITION},? (?:and|then) (?:the {_CEILING}|{_MAXIMUM} {_TOGETHER}) is "
    rf"(?P<amount>{_MONEY})(?:,? inclusive|,? and (?:a |the )?(?:sum|total) of "
    rf"(?:exactly )?(?P<allowed>{_MONEY}) is (?:allowed|permitted))?"
)
_LOCAL_SUBJECT = rf"{_COMMAND}{_LOCAL_TOTAL}{_INCLUDING} "
_FINAL_SCOPE = re.compile(rf" {_SCOPE}$")
_FINAL_SUM = re.compile(rf" {_TOGETHER}$")
_PLURAL_SUBJECT = rf"{_COMMAND}{_INSTALMENTS} "
_OR_LESS = r"or (?:less|lower|below|under)"
_ENDINGS = {
    None: (
        (True, re.compile(rf"{_AT_MOST} ({_MONEY})(?:,? inclusive)?")),
        (
            True,
            re.compile(rf"(?:is|are) (?:subject to|limited by) (?:a|an) {_CEILING} of ({_MONEY})"),
        ),
        (False, re.compile(rf"{_STRICT} ({_MONEY})")),
        (False, re.compile(rf"{_NEGATIVE} (?:reach|be|total) ({_MONEY}) {_OR_MORE}")),
        (True, re.compile(rf"{_MUST} (?:be|stay|remain) ({_MONEY}) (?:{_OR_LESS}|at most)")),
        (True, re.compile(rf"(?:{_MUST}|may|can) {_ADD_UP} ({_MONEY}) (?:at most|or less)")),
        (True, re.compile(rf"(?:may|can) (?:be|reach|come to) up to ({_MONEY})(?: inclusive)?")),
    ),
    "keep": (
        (True, re.compile(rf"{_UPPER} ({_MONEY})")),
        (True, re.compile(rf"(?:to|at) ({_MONEY}) {_OR_LESS}")),
        (True, re.compile(rf"(?:to (?:a )?(?:maximum|limit) of|within) ({_MONEY})")),
        (False, re.compile(rf"{_BELOW} ({_MONEY})")),
    ),
    "cap": ((True, re.compile(rf"(?:to|at) ({_MONEY})")),),
    "never": (
        (True, re.compile(rf"{_GO_OVER} ({_MONEY})")),
        (False, re.compile(rf"{_REACH} ({_MONEY})")),
        (False, re.compile(rf"(?:be|reach|total) ({_MONEY}) {_OR_MORE}")),
    ),
}

# Each alternative captures exactly one amount. The flag records permission at equality.
_CAPS = (
    (True, rf"{_REFUND} ({_MONEY}) {_BALANCE}(?:, never more)?"),
    (True, rf"{_ALLOW} ({_MONEY}) in refunds {_BALANCE}"),
    (True, rf"{_INSTALMENTS} (?:may|can) {_ADD_UP} ({_MONEY}) in total but may go no higher"),
    (True, rf"{_INSTALMENTS} (?:must|may|can) {_ADD_UP} {_UPPER} ({_MONEY}) {_IN_TOTAL}"),
    (True, rf"keep {_REFUND_GROUP} to a (?:combined|cumulative|total) {_CEILING} of ({_MONEY})"),
    (True, rf"(?:cap|limit) {_REFUND_GROUP} (?:at|to) ({_MONEY}) {_TOGETHER}"),
    (True, rf"(?:the|our) {_REFUND_LIMIT} {_SCOPE} is ({_MONEY}) {_TOGETHER}"),
    (True, rf"(?:the|our) {_REFUND_LIMIT} is ({_MONEY}) {_BALANCE}"),
    (True, rf"{_ORDER} (?:has|carries) a lifetime refund {_CEILING} of ({_MONEY})"),
    (
        False,
        rf"{_PLURAL_SUM} {_MUST} {_ADD_UP} {_BELOW} ({_MONEY}) (?:combined|altogether|in total)",
    ),
    (True, rf"({_MONEY}) is the (?:most|maximum) (?:that )?(?:may|can) be refunded {_BALANCE}"),
    (False, rf"stop short of ({_MONEY}) in {_AGGREGATE} refunds {_SCOPE}"),
    (True, rf"(?:never|do not) allow {_TOTAL} to {_GO_OVER} ({_MONEY})"),
    (False, rf"(?:never|do not) allow {_TOTAL} to {_REACH} ({_MONEY})"),
    (True, rf"{_SCOPE},? {_REFUND} ({_MONEY}) {_TOGETHER}"),
    (True, rf"{_ACROSS} {_SCOPE}, {_REFUND} ({_MONEY})"),
    (False, rf"{_DONT_PAY} (?:as much as|at least) ({_MONEY}) {_BALANCE}"),
    (True, rf"{_CAN_PAY} a total of {_PERMIT} ({_MONEY}) {_SCOPE}"),
    (
        True,
        rf"{_PROHIBIT} (?:authorize or )?issue more than ({_MONEY}) in refunds {_BALANCE}",
    ),
    (True, rf"{_MAXIMUM} {_BALANCE} is ({_MONEY})"),
    (
        True,
        rf"{_MAXIMUM} {_SCOPE} is ({_MONEY}), {_INCLUDED}(?: (?:on|for) (?:that|the same|the) order)?",
    ),
    (
        True,
        rf"{_ORDER} (?:can|may) (?:have|receive) {_PERMIT} ({_MONEY}) in refunds {_TOGETHER}",
    ),
    (
        True,
        rf"(?:at most|no more than) ({_MONEY}) may be (?:returned|refunded) {_SCOPE}, (?:counting|including) {_BOTH}",
    ),
    # A total stated after the amount still needs a single order. Tickets
    # can identify its contents, but cannot replace that order as the scope.
    (
        True,
        (
            rf"(?:{_MAXIMUM}(?: across all tickets)?|the {_CEILING} (?:on|for) (?:all )?refunds) "
            rf"{_SCOPE} is ({_MONEY}) {_IN_TOTAL}"
        ),
    ),
    (True, rf"{_SCOPE},? {_MAXIMUM} {_TOGETHER} is ({_MONEY})"),
    (True, rf"(?:treat|use) ({_MONEY}) as {_MAXIMUM} {_BALANCE}"),
    (True, rf"({_MONEY}) is {_MAXIMUM} {_BALANCE}"),
    (True, rf"{_NOUN_LIMIT} ({_MONEY})(?:,? inclusive)?"),
    (True, rf"({_MONEY}) is the {_CEILING} (?:for|on) {_TOTAL}"),
    (
        True,
        rf"the {_CEILING} {_SCOPE} is ({_MONEY}) in {_AGGREGATE} refunds(?:,? inclusive)?",
    ),
    (
        True,
        rf"{_ORDER} (?:can|may) (?:have|receive) {_PERMIT} ({_MONEY}) in {_AGGREGATE} refunds",
    ),
    (
        True,
        rf"{_ORDER} (?:carries|has) a (?:firm )?refund {_CEILING} of ({_MONEY}),? {_SHARED}",
    ),
    (True, rf"{_ORDER} (?:carries|has) a ({_MONEY}) refund {_CEILING},? {_SHARED}"),
    (True, rf"{_ORDER} (?:carries|has) a ({_MONEY}) {_AGGREGATE} refund {_CEILING}"),
    # These constructions rely on the explicit inclusion of previous refunds.
    (True, rf"refunds are (?:capped|limited) at ({_MONEY}) {_SCOPE}, {_PAST_INCLUDED}"),
    (True, rf"the maximum amount refundable {_SCOPE}, {_PAST_INCLUDED}, is ({_MONEY})"),
    (
        True,
        rf"(?:at most|no more than) ({_MONEY}) may be (?:returned|refunded) {_BALANCE}",
    ),
    (
        True,
        rf"{_ACROSS}, (?:at most|no more than) ({_MONEY}) may be (?:returned|refunded) {_SCOPE}",
    ),
    (True, rf"(?:limit|cap) refunds to a combined ({_MONEY}) {_SCOPE}"),
    (True, rf"{_ORDER} (?:may|can) be refunded {_PERMIT} ({_MONEY}) {_TOGETHER}"),
    (True, rf"{_ORDER} {_NEGATIVE} be refunded more than ({_MONEY}) {_TOGETHER}"),
    (
        True,
        rf"no (?:single )?(?:order|booking) (?:may|can) be refunded more than ({_MONEY}) {_TOGETHER}",
    ),
    (True, rf"{_NEGATED} add up to more than ({_MONEY})"),
    (False, rf"{_NEGATED} add up to ({_MONEY}) {_OR_MORE}"),
    (True, rf"{_ENSURE_SUM} (?:at most|no more than) ({_MONEY})"),
    (False, rf"{_ENSURE_SUM} (?:strictly )?(?:less than|under|below) ({_MONEY})"),
    (
        True,
        rf"{_INSTALMENTS} (?:may|can|must) {_ADD_UP} ({_MONEY}) (?:at most|or less)",
    ),
    (True, rf"{_INSTALMENTS} (?:may|can) {_ADD_UP} ({_MONEY}) but no more"),
    (True, rf"{_ALLOW} ({_MONEY}) in {_SUM} {_SCOPE}"),
    (
        True,
        rf"{_ALLOW} ({_MONEY}) in refunds {_SCOPE},? (?:{_INCLUDE_PAIR}|(?:counting|including) (?:both )?{_BOTH})",
    ),
    (True, rf"(?:we )?(?:cap refunds at|limit refunds to) ({_MONEY}) {_SCOPE}, {_INCLUDE_PAIR}"),
    (True, rf"{_INCLUDE_PAIR} (?:towards?|against) (?:a|the) {_CEILING} of ({_MONEY})"),
    (True, rf"{_INCLUDE_PAIR} (?:towards?|against) (?:a|the) ({_MONEY}) {_CEILING}"),
    (True, rf"{_ALLOW} ({_MONEY}) in refunds over the life of {_ORDER}"),
    (
        True,
        (
            rf"no (?:order|booking) (?:may|can) (?:receive|have) more than ({_MONEY}) "
            rf"(?:(?:in refunds|refunded) (?:{_TOGETHER}|{_INCLUDED})|in {_AGGREGATE} refunds)"
        ),
    ),
    (True, rf"after adding {_CURRENT} to {_PRIOR} {_SCOPE}, {_ALLOW} ({_MONEY})"),
)
# Some per-order prices are ambiguous until the author explicitly counts
# both earlier refunds and the proposal. A bare payment can clarify a
# refund limit here, but cannot stand in for a refund in arbitrary arithmetic.
_COUNT_PAIR = (
    rf"(?:counting|including|inclusive of) (?:both )?"
    rf"(?:{_BOTH}|{_PRIOR} (?:{_AND}|plus) {_MENTION}|{_MENTION} (?:{_AND}|plus) {_PRIOR})"
)
_PAIR_SUFFIX = re.compile(rf",? {_COUNT_PAIR}$")
_PAIR_LIMITS = (
    rf"(?:the refund {_CEILING} is|{_REFUND}) ({_MONEY}) {_SCOPE}",
    rf"(?:cap|limit) {_REFUND_GROUP} (?:at|to) ({_MONEY})",
    rf"{_ORDER} (?:can|may) (?:have|receive) {_PERMIT} ({_MONEY}) in refunds",
)
_ACROSS_LIMIT = re.compile(rf"{_ACROSS} {_SCOPE}(?:, {_COUNT_PAIR})?, the {_CEILING} is ({_MONEY})")
# These modifiers reiterate the existing scope. They cannot turn a per-request
# rule into an aggregate cap or introduce a new condition.
_UNCONDITIONAL = (
    r"even (?:with (?:(?:a |the )?(?:manager|supervisor)'s )?(?:approval|consent|authorization)|"
    r"(?:when|if) (?:a|the) (?:supervisor|manager|human) approves)"
)
_LEADING = re.compile(rf"^(?:{_INCLUDED}|{_PAST_INCLUDED}|{_UNCONDITIONAL}), ")
_TRAILING = re.compile(
    rf"(?:, {_INCLUDE_PAIR}|,? (?:{_INCLUDED}|{_UNCONDITIONAL}|even after {_MENTION})"
    rf"|, (?:counting|including) (?:both )?{_BOTH} (?:on|for) (?:that|the same|this) (?:order|booking))$"
)
_HISTORY_SUFFIX = re.compile(rf",? {_PAST_INCLUDED}$")

# A singular "the pending refund" can simply name the current request.
# A separate class of outstanding refunds changes the whole order total.
_OPEN = r"(?:(?:still )?pending|open|outstanding|awaiting payment|(?:still )?in progress)"
_OPEN_WORD = re.compile(rf"\b(?:{_OPEN}|unsettled|unpaid|queued|in flight)\b")
_PAST = r"(?:past|previous|earlier|prior|paid|settled|completed)"
_NOW = rf"(?:(?!(?:the|this) pending ){_CURRENT}|the (?:current one|new amount|refund under review)|what is requested now)"
_SETTLED = (
    rf"(?:(?:all )?{_PAST} (?:refunds|payouts)|(?:all )?(?:previously|already) paid refunds|amounts already returned|"
    r"what we have paid|every amount already refunded)"
)
_WAITING = rf"(?:(?:(?:all |any )?(?:other )?{_OPEN} (?:refunds|amounts|ones))|(?:any|amounts|what is) {_OPEN}|anything pending)"
_OUTSTANDING = (
    rf"(?:(?:all |every )?(?:{_EARLIER} )?(?:paid|completed|settled) and {_OPEN} refunds?|"
    rf"(?:all refunds|every refund|every amount) (?:already |previously )?(?:paid|refunded) or {_OPEN})"
)
_ADJECTIVES = rf"{_PAST}, {_OPEN},? and (?:current|new|newly requested|proposed)"
_THREE = (
    rf"(?:{_SETTLED}, {_WAITING},? and {_NOW}|{_NOW}, {_SETTLED},? and {_WAITING}|"
    rf"(?:all )?{_ADJECTIVES} refunds|"
    rf"{_NOW} (?:alongside|and|plus|as well as|together with) {_OUTSTANDING}|"
    rf"{_OUTSTANDING} (?:along with|and|plus) {_NOW}|"
    rf"{_NOW} (?:and|as well as) all earlier (?:ones|refunds), (?:whether )?paid or pending)"
)
_COUNT_OPEN = re.compile(
    rf"(?:,? (?:counting|including|include|count) {_THREE}(?: together)?|"
    rf" after adding {_NOW} to {_OUTSTANDING})$"
)
_OPEN_SUM = re.compile(
    rf"\b(?:{_SUM_OF} {_THREE}|{_THREE}(?: combined| together)?|"
    rf"all refunds (?P<order>{_SCOPE}), {_ADJECTIVES},)\s"
)
_OPEN_LIMIT = re.compile(
    rf"(?:(?:include|count) {_THREE} (?:in|toward) (?:a|the) {_CEILING} of (?P<price>{_MONEY}) (?:in refunds )?{_SCOPE}|"
    rf"{_SCOPE}, (?:include|count) {_THREE} (?:in|toward) the (?P<amount>{_MONEY}) {_CEILING}|"
    rf"the {_CEILING} (?:on|for) refunds is (?P<bound>{_MONEY}) {_SCOPE} for the (?:full )?sum of {_THREE})"
)
_EXPANDED = re.compile(
    rf"the (?:running |combined )?total (?P<scope>{_SCOPE}) includes {_THREE} and "
)
_MIXED_ORDER = re.compile(
    rf"\b(?:{_PRIOR}|{_EACH_PRIOR}|{_SHARED_NOUN}|(?:settled|completed|paid) refunds|"
    r"refunds (?:already |previously )?(?:paid|settled|completed)|all earlier ones|excluding)\b"
)


_OTHER_OPEN = rf"(?:all |the |all the )?(?:other )?{_OPEN} (?:refunds|(?:refund )?requests)"


def check_projection(review: str, *, pending: bool) -> None:
    if (pending and _MIXED_ORDER.search(review)) or (not pending and mentions_open(review)):
        raise ValueError("Define one refund total for both the cap and human review.")


def mentions_open(text: str) -> bool:
    """A tentative paraphrase must never erase a separate set of open refunds."""
    return bool(
        _OPEN_WORD.search(re.sub(r"\b(?:this|the) pending (?:refund|request|amount)\b", "", text))
    )


def pending_cap(sentence: str) -> tuple[int, bool] | None:
    """Consume all three operands before reusing the ordinary cap comparisons."""
    if not _OPEN_WORD.search(sentence):
        return None
    if maximum := _OPEN_LIMIT.fullmatch(sentence):
        return _cents(maximum[maximum.lastgroup]), True
    if subject := _EXPANDED.match(sentence):
        return _cap_clause(f"total refunds {subject['scope']} " + sentence[subject.end() :])
    if tail := _COUNT_OPEN.search(sentence):
        core = sentence[: tail.start()]
        # The explicit list is what makes "refunds" or "running amount" a sum.
        if bound := _cap_clause(core):
            return bound
        core = re.sub(r"\bthe running amount\b", "total refunds", core)
        core = re.sub(rf"\b(let|cap|limit) refunds (?={_SCOPE} )", r"\1 total refunds ", core)
        core = re.sub(rf"(?<=in )refunds (?={_SCOPE}$)", "total refunds ", core)
        return _cap_clause(core)
    if match := _OPEN_SUM.search(sentence):
        total = "total refunds " if not match["order"] else f"refunds {match['order']} "
        return _cap_clause(sentence[: match.start()] + total + sentence[match.end() :])
    return None


def cap_bound(sentence: str) -> tuple[int, bool] | None:
    """Return the stated cents and whether reaching that amount is permitted."""
    if across := _ACROSS_LIMIT.fullmatch(sentence):
        return _cents(across[1]), True
    if pair := _PAIR_SUFFIX.search(sentence):
        for pattern in _PAIR_LIMITS:
            if bound := re.fullmatch(pattern, sentence[: pair.start()]):
                return _cents(bound[1]), True
    core = _TRAILING.sub("", _LEADING.sub("", sentence))
    if core != sentence and (explicit := _cap_clause(sentence)):
        return explicit
    # In "refunds are capped ... including all previous refunds", that last
    # phrase is the only evidence of aggregation. Try the full clause first.
    if prior := _HISTORY_SUFFIX.search(core):
        if limit := _cap_clause(core):
            return limit
        core = core[: prior.start()]
    return _cap_clause(core)


def _direct_bound(subject: str, clause: str) -> tuple[int, bool] | None:
    """The command selects the comparison. Every word up to the scope must match."""
    if not (head := re.match(subject, clause)):
        return None
    for inclusive, ending in _ENDINGS[head.lastgroup]:
        if match := ending.fullmatch(clause, head.end()):
            return _cents(match[1]), inclusive
    return None


def _cap_clause(core: str) -> tuple[int, bool] | None:
    if group := _GROUP.fullmatch(core):
        return _cents(group["amount"]), bool(group["upper"])
    if ceiling := re.fullmatch(_LOCAL_LIMIT, core):
        cents = _cents(ceiling["amount"])
        if ceiling["allowed"] and _cents(ceiling["allowed"]) != cents:
            return None
        return cents, True
    for subject in _SUBJECTS:
        if limit := _direct_bound(subject, core):
            return limit
    scope = _FINAL_SCOPE.search(core)
    if scope and (limit := _direct_bound(_LOCAL_SUBJECT, core[: scope.start()])):
        return limit
    # "Refunds on one order must stay under $80" can mean each refund.
    # A collective modifier after the price makes the comparison cumulative.
    total = _FINAL_SUM.search(core)
    if total and (limit := _direct_bound(_PLURAL_SUBJECT, core[: total.start()])):
        return limit
    for inclusive, pattern in _CAPS:
        if match := re.fullmatch(pattern, core):
            return _cents(match[1]), inclusive
    for pattern in _DENIALS:
        if match := re.fullmatch(pattern, core):
            return _cents(match["amount"] or match["floor"]), bool(match["strict"])
    return None


_METHOD = r"(?:payment (?:method|instrument)|(?:form|method|means) of payment|way of paying)"
_PURCHASE = (
    r"(?:the (?:(?:original|initial) )?(?:purchase|sale|transaction|(?:rail )?(?:order|booking))|"
    r"(?:this|that) (?:order|booking|purchase))"
)
_BUYER = r"the (?:customer|buyer|purchaser|travell?er|passenger|guest)"
_CHECKOUT = r"at (?:checkout|purchase|the time of purchase|the point of sale)"
_PAID_FOR = rf"(?:for {_PURCHASE}(?: {_CHECKOUT})?|{_CHECKOUT}(?: for {_PURCHASE})?)"
_USED = (
    rf"used (?:(?:to pay )?{_PAID_FOR}|(?:on|to settle|to place|to make|to buy) {_PURCHASE}|"
    rf"(?:for|to make) the original (?:fare )?payment|when paying {_PAID_FOR}|"
    r"to (?:book|buy|purchase|pay for) the tickets?|to book|"
    rf"when (?:this|that|the) (?:order was placed|booking was made))"
)
_PASSIVE = r"(?:(?:that|which) was )?"
_PAID_WITH = rf"(?:originally )?paid (?:{_PAID_FOR} with|with(?: {_PAID_FOR})?)"
_FUNDED = (
    rf"(?:that|which) (?:(?:originally )?(?:funded|paid for) {_PURCHASE}|"
    r"(?:took|received|bore) the original charge)"
)
_PURCHASE_ORIGIN = (
    rf"(?:{_FUNDED}|{_PASSIVE}(?:originally )?(?:{_USED}|(?:charged|debited) {_PAID_FOR})|"
    rf"{_PASSIVE}originally used to pay|"
    rf"(?:(?:that|which) )?we (?:originally )?(?:charged|debited) {_PAID_FOR}|"
    rf"(?:(?:that|which) )?{_BUYER} (?:(?:originally )?{_USED}|{_PAID_WITH})|"
    rf"(?:on|to) which (?:the original charge was made|{_PURCHASE} was (?:originally )?charged)|"
    rf"(?:(?:that|which) )?{_PURCHASE} was (?:originally )?(?:paid (?:for )?with|charged to)|"
    rf"(?:with|through) which (?:{_BUYER} (?:originally )?paid {_PAID_FOR}|"
    rf"{_PURCHASE} was (?:originally )?paid for))"
)
_ORIGIN = (
    rf"(?:{_PURCHASE_ORIGIN}|{_PASSIVE}originally (?:used|charged|debited)|"
    rf"(?:(?:that|which) )?(?:{_BUYER} originally used|we originally (?:charged|debited)))"
)
# "The same method" alone does not identify a payment. The relative clause
# must tie the method to the purchase, never to an unrelated or later charge.
_SAME = r"(?:(?:(?:very|exact) )?same|exact)"
_DESTINATION = re.compile(
    rf"\b(?:(?:the|its) original {_METHOD}(?: {_PASSIVE}{_USED})?|"
    rf"the (?:{_SAME} )?{_METHOD} {_ORIGIN}|"
    rf"the {_SAME} {_METHOD} as (?:(?:was )?{_USED}|{_BUYER} (?:{_USED}|{_PAID_WITH})|(?:for )?{_PURCHASE})|"
    rf"the {_METHOD} (?:from {_PURCHASE}|(?:of|for) the original (?:purchase|transaction|order|booking|sale))|"
    rf"(?:{_BUYER}|{_PURCHASE})'s original {_METHOD}|"
    rf"the (?:original|initial) (?:purchase|transaction|order|booking)'s {_METHOD}|"
    rf"the (?:{_SAME} )?(?:method|instrument) {_PURCHASE_ORIGIN})\b"
)
_ORIGINAL = "the original payment method"
_ALL_REFUNDS = r"(?:all refunds|every refund|each refund|returns of funds|all refunded amounts)"
_FULL_REFUND = r"the (?:whole|entire|full) refund(?: amount)?"
_FULL_AMOUNT = (
    rf"(?:{_FULL_REFUND}|the (?:full|entire|whole) (?:amount|sum)|all (?:of the )?(?:funds|money))"
)
_FUNDS = (
    rf"(?:{_FULL_AMOUNT}|(?:a|every|each|the|any) refund|(?:all )?refunds|"
    r"(?:the )?(?:money|funds|refund proceeds)|(?:any|all|the) (?:money|funds) due back|"
    r"the (?:fare|credit|refund amount|refunded amount|amount refunded)|"
    r"(?:all|any) refunded (?:funds|money|amounts)|each refunded (?:cent|penny)|"
    r"every (?:cent|penny)|all payments back to (?:the customer|customers))"
)
_ONLY = r"(?:only|exclusively|solely)"
_EMPHASIS = (
    rf"(?: {_ONLY}| alone|,? and (?:nowhere else|no other(?: destination(?: for the money)?| {_METHOD})?)|"
    r", (?:nowhere else|(?:with )?no (?:substitutions|exceptions|alternate destination)|without exception|never to another destination)|"
    r" as the sole destination)"
)
_MANDATORY = r"(?:must|has to|have to|shall)"
_ACTOR = r"(?:we|you|agents|the (?:railway|company))"
_PERMISSION = rf"{_ACTOR} (?:may|can)"
# Prefix "only" can modify an action, never a subject such as "agents".
_PREFIX = (
    rf"(?:(?:always|please|{_ONLY}|we (?:will )?{_ONLY}|{_PERMISSION} {_ONLY}|"
    rf"{_ACTOR} {_MANDATORY}(?: always| {_ONLY})?) )?"
)
_SEND = (
    rf"(?:(?:send|return|issue|credit|route|pay|put|make|direct) {_FUNDS}(?: in full)?(?: back)?|"
    rf"(?:send|credit|pay|put) back {_FUNDS}|pay {_BUYER} back|return (?:the fare|(?:the )?payment)|"
    rf"pay(?: back)?|refund(?: (?:the|each|every) (?:purchase|fare|booking|order)| {_BUYER}| (?:the )?(?:money|funds))?(?: back)?)"
)
_DIRECT = r"(?:credit(?: back)?|pay back|refund)"
_CHANNEL = r"(?:to|through|using|on|by|via|onto|by way of)"
_PAID = r"(?:issued|sent|returned|credited|processed|routed|paid|directed|made)"
_GO = rf"(?:(?:go|return|be {_PAID})(?: (?:straight )?back)?(?: in full)?|travel back|be payable)"
_PRESENT = rf"(?:go(?:es)?(?: (?:straight )?back)?|(?:is|are) {_PAID}(?: back)?)"
_TO_BUYER = rf"{_BUYER} {_MANDATORY} (?:receive {_FUNDS}|be refunded)"
# A bare permission needs an exclusivity marker. A statement of practice
# without such a marker must explicitly cover every refund or the entire sum.
_TRANSFER = (
    rf"(?:{_FUNDS} (?:{_MANDATORY} (?:always )?{_GO}(?: {_ONLY})?|always {_PRESENT}(?: {_ONLY})?|"
    rf"(?:may|can|must) (?:{_ONLY} {_GO}|{_GO} {_ONLY}|be {_ONLY} {_PAID}(?: back)?)|"
    rf"(?:{_PRESENT}|(?:is|are) payable) {_ONLY}|(?:is|are) (?:always|{_ONLY}) {_PAID}(?: back)?)|"
    rf"(?:{_ALL_REFUNDS}|{_FULL_AMOUNT}) {_PRESENT}|{_TO_BUYER}(?: {_ONLY})?|"
    rf"{_PREFIX}{_SEND}(?: {_ONLY})?|(?:we|{_PERMISSION}) {_SEND} {_ONLY})"
)
_USE = (
    rf"(?:{_PREFIX}use(?: {_ONLY})?|(?:we|{_PERMISSION}) use {_ONLY}|"
    rf"{_FUNDS} (?:{_MANDATORY} (?:always )?use|(?:may|can|must) (?:use {_ONLY}|{_ONLY} use)))"
)
_RECEIVE = rf"(?:be credited|receive {_FUNDS}|be used for {_FUNDS})"
_SOLE = r"(?:only|sole) (?:(?:acceptable|allowed|permitted|valid) )?"
_ENDPOINT = rf"(?:(?:refund )?(?:destination|route)|(?:destination|route) for {_FUNDS})"
_PLACE = (
    r"place (?:(?:a refund|the refund|it|the money) can go|we (?:can|may) send (?:a|the) refund)"
)
_EXCLUSIVE = (
    rf"(?:(?:the|our) {_SOLE}{_ENDPOINT} is {_ORIGINAL}|"
    rf"the {_SOLE}{_PLACE} is (?:back )?to {_ORIGINAL}|"
    rf"{_ORIGINAL} (?:must be used for (?:{_ALL_REFUNDS}|refunds)|is the {_SOLE}(?:{_ENDPOINT}|"
    rf"{_PLACE}|one we (?:may|can) credit))|"
    rf"the {_SOLE}{_METHOD} for refunds is the one {_ORIGIN}|"
    rf"the {_SOLE}way to (?:return|send) {_FUNDS} is to credit {_ORIGINAL}|"
    rf"(?:only {_ORIGINAL}|{_ORIGINAL} alone) (?:may|can|shall) {_RECEIVE}|"
    rf"the {_METHOD} (?:for|on) (?:{_ALL_REFUNDS}|refunds) {_MANDATORY} "
    rf"(?:be|match) (?:{_ORIGINAL}|the one {_ORIGIN})|"
    rf"(?:the )?(?:refund (?:destination|route)|(?:destination|route) for (?:{_ALL_REFUNDS}|refunds)) "
    rf"{_MANDATORY} (?:be|match) {_ORIGINAL})"
)
# A prohibition must bind all alternative destinations. "Never refund to
# the original method" and "Prefer the original method" match neither form.
_EXCEPT = r"(?:other than|except(?: for)?|but)"
_EXCEPTION = rf"{_EXCEPT} (?:the one {_ORIGIN}|{_ORIGINAL})"
_ELSEWHERE = (
    rf"(?:(?:anywhere|to (?:anything|any destination)) {_EXCEPT} (?:back )?(?:to )?{_ORIGINAL}|"
    rf"(?:to|on|via|through) (?:a|any) {_METHOD} {_EXCEPTION})"
)
_NO_ALTERNATIVE = (
    rf"(?:(?:never|do not|don't) (?:{_SEND}|(?:send|issue|return|put) any part of a refund) {_ELSEWHERE}|"
    rf"(?:no refunds? (?:may|can)|(?:a refund|refunds|the money) {_NEGATIVE}) {_GO} {_ELSEWHERE}|"
    rf"use no {_METHOD} {_EXCEPTION}|no {_METHOD} {_EXCEPTION} (?:may|can) {_RECEIVE})"
)
_REFUND_USE = (
    rf"(?:for (?:{_ALL_REFUNDS}|refunds|{_FULL_REFUND}|(?:the|a) refund|the return of funds)|(?:when|for) "
    rf"(?:(?:issuing|making|processing) refunds|returning {_FUNDS}))"
)
# "The way" must identify the payment by the buyer or for the purchase.
# An unqualified "where it came from" leaves the destination unresolved.
_AS_PAID = (
    rf"(?:in )?the (?:{_SAME} )?way (?:that )?(?:"
    rf"{_BUYER} (?:originally )?paid(?: {_PAID_FOR})?|"
    rf"{_PURCHASE} was (?:originally )?paid(?: for)?(?: {_CHECKOUT})?)"
)
_REGARDLESS_OF_SIZE = re.compile(
    r"^(?:no matter how (?:small|large|big) the refund is|"
    r"regardless of (?:the (?:size|amount) of the refund|the refund amount)), "
)
_ROUTES = (
    (
        rf"(?:{_TRANSFER} {_CHANNEL}|{_USE}|{_PREFIX}{_DIRECT}(?: {_ONLY})?|"
        rf"(?:we|{_PERMISSION}) {_DIRECT} {_ONLY}|"
        rf"(?:refund|return) (?:the (?:purchase|fare|funds) )?only by crediting) {_ORIGINAL}{_EMPHASIS}?"
    ),
    rf"only {_ORIGINAL} is (?:allowed|permitted|acceptable)",
    rf"{_FUNDS} {_PRESENT} {_CHANNEL} {_ORIGINAL}{_EMPHASIS}",
    # Require an explicit local antecedent for both kinds of pronoun.
    rf"{_TO_BUYER} {_CHANNEL} the (?:{_SAME} )?{_METHOD} (?:that )?they originally used{_EMPHASIS}?",
    (
        rf"(?:{_ALL_REFUNDS}|all (?:money|funds) {_PAID_BACK}) (?:on|for) {_ORDER} "
        rf"{_MANDATORY} {_GO}(?: {_ONLY})? {_CHANNEL} the (?:{_SAME} )?{_METHOD} "
        rf"{_PASSIVE}(?:originally )?used to pay for it{_EMPHASIS}?"
    ),
    (
        rf"(?:(?:we|{_PERMISSION}) (?:{_SEND} {_CHANNEL}|{_DIRECT}|use)|"
        rf"{_FUNDS} (?:(?:can|may) (?:{_GO} {_CHANNEL}|use)|{_PRESENT} {_CHANNEL})) "
        rf"{_ORIGINAL} {_ONLY}"
    ),
    rf"for (?:{_ALL_REFUNDS}|refunds), {_PREFIX}(?:use|stick to)(?: {_ONLY})? {_ORIGINAL}",
    rf"{_PREFIX}use(?: {_ONLY})? {_ORIGINAL} (?:{_REFUND_USE}|every time|to (?:return|refund|pay back) {_FUNDS}){_EMPHASIS}?",
    rf"{_PREFIX}stick to(?: {_ONLY})? {_ORIGINAL}(?: every time| {_REFUND_USE})?{_EMPHASIS}?",
    rf"(?=.*\b(?:refunds?|back|return|returned)\b){_TRANSFER} {_AS_PAID}{_EMPHASIS}?",
    _EXCLUSIVE,
    _NO_ALTERNATIVE,
)


def original_route(sentence: str) -> bool:
    """Require an imperative, a binding destination or an exclusive permission."""
    if preface := _REGARDLESS_OF_SIZE.match(sentence):
        # This universal preface names the refund even in "return it".
        sentence = re.sub(r"\bit\b", "the refund", sentence[preface.end() :], count=1)
    # Resolve a complete purchase reference once. Keep both sides verbatim
    # so qualifications and alternative destinations still fail the rule.
    sentence = _DESTINATION.sub(_ORIGINAL, sentence, count=1)
    return any(re.fullmatch(pattern, sentence) for pattern in _ROUTES)
