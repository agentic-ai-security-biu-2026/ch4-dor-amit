"""Parse the human decision, its one-use constraint and its lifetime as a single action."""

import re

from .quantities import _DURATION, _seconds

_MODIFIER = r"(?:exact|specific|particular|individual|proposed|requested|precise|pending|current)"
_EMPHASIS = (
    r"(?: alone| itself| individually| specifically| and no other| only(?! (?:if|while|when)\b))?"
)
_IDENTIFIED = rf"(?:(?:that|this)(?: (?:{_MODIFIER}|one|very))?|the {_MODIFIER})"
_CONTEXT = (
    r"(?:in question|at hand|in hand|going out|(?:now )?(?:under consideration|proposed|requested)|"
    r"(?:(?:now )?being|to be) (?:issued|made|paid(?: out)?|processed|released|requested|claimed|sent|disbursed)|"
    r"(?:you are|we are|you're|we're) (?:issuing|making|paying(?: out)?|processing|sending|releasing|working on|"
    r"about to (?:issue|pay(?: out)?|make|send|release)))"
)
# The amount belongs to this refund. A new amount, range or ceiling is a separate condition.
_AMOUNT = r"(?: and its (?:exact )?amount| for the (?:exact )?amount (?:requested|proposed))?"
_REFUND = rf"refund(?: {_CONTEXT})?{_AMOUNT}{_EMPHASIS}"
_REPEATED = "|".join(
    f"{scope} and {scope} alone" for scope in ("this request", "this refund request", "this refund")
)
_SPECIFIC_PAYMENT = (
    rf"(?:this|that|the) (?:specific|exact|particular|proposed|pending) "
    rf"(?:payment|payout)(?: {_CONTEXT})?"
)
_EXACT = (
    rf"(?:{_REPEATED}|{_IDENTIFIED} (?:refund )?request\b{_EMPHASIS}|"
    rf"{_SPECIFIC_PAYMENT}{_EMPHASIS}|"
    rf"the refund {_CONTEXT}{_AMOUNT}{_EMPHASIS}|"
    rf"the refund itself|each refund individually|"
    rf"(?:{_IDENTIFIED}|(?:the|this|that) (?:{_MODIFIER} )?new) {_REFUND})"
)
_PERSON = r"a (?:human(?: reviewer| approver| agent| being)?|(?:real )?person)"
_AUTH = r"(?:approval|permission|authori[sz]ation|sign-?off|clearance|consent|go-ahead|ok(?:ay)?)"
_SINGLE_USE = r"(?:single[ -]use|one[ -](?:time|off|use))"
_SINGLE = rf"{_SINGLE_USE} "
_EXPLICIT = r"(?:(?:express|explicit|personal|mandatory)(?:,(?= (?:single|one)[ -]))? )?"
_DIRECTLY = r"(?:(?:first|expressly|explicitly|personally|specifically(?: and explicitly)?) )?"
_MUST = r"(?:must|needs to|has to|is required to)"
_WE_NEED = r"(?:you|we)(?:'ll| will)? need"
_WE_MUST = rf"(?:(?:you|we) (?:must|have to)|{_WE_NEED} to)"
_REQUIRE = (
    r"(?:require|obtain|get|secure|use|insist on|(?:proceed only|only proceed) (?:with|on)|"
    rf"{_WE_MUST} (?:receive|obtain|secure|get|have)|"
    r"(?:do not|don't|never) (?:pay|proceed|issue the refund) without|"
    rf"{_WE_NEED}|agents need|agents (?:need to|must|have to) (?:have|get|obtain|secure)|"
    r"(?:it|each (?:refund|payout)|a (?:new )?refund|the new refund) (?:needs|requires|must have))"
)
_ONLY = r"(?:specifically|precisely|solely|exclusively|only|just)"
_EXCLUSIVE = rf"(?:{_ONLY} )?"
_BIND = (
    rf"(?:(?:{_ONLY}|issued) for|for {_ONLY}|for|of|on|specific to|"
    rf"(?:tied|bound|limited) {_EXCLUSIVE}to|covering {_ONLY}|unique to) {_EXACT}"
)
_BY = rf"(?:from|by|(?:granted|given|issued) by) {_PERSON}"
_NEEDED = rf"(?:is (?:required|mandatory|necessary)|{_MUST} be (?:obtained|secured|granted|given|provided))"
_MANDATE = (
    rf"(?:(?:require|get|{_WE_NEED}|{_WE_MUST} get) {_PERSON} to|"
    rf"(?:it is (?:mandatory|required|necessary) for) {_PERSON} to|"
    rf"(?:(?:{_WE_MUST} )?have|require that) {_PERSON})"
)
_GIVE = (
    rf"(?:(?:{_PERSON} {_MUST}|{_MANDATE}) {_DIRECTLY}(?:give|grant|issue|provide)|"
    rf"{_PERSON} {_MUST} have {_DIRECTLY}(?:given|granted|issued|provided))"
)


def _human_grant(single: str) -> str:
    noun = rf"{_EXPLICIT}{single}{_AUTH}"
    return (
        rf"(?:{_PERSON}'s {noun}|(?:an? )?{_EXPLICIT}{single}human(?:-issued)? {_AUTH}|"
        rf"(?:a )?human(?:-issued)? {noun}|(?:(?:an?|the) )?{noun} {_BY})"
    )


def _obligation(single: str) -> str:
    """An approval noun must link an actual person and one particular refund."""
    # A bare "request from a human" might refer to the requester, not the approver.
    # Require a granting verb when the person appears after the request.
    noun = rf"{_EXPLICIT}{single}{_AUTH}"
    human = _human_grant(single)
    permission = (
        rf"(?:{human} {_BIND}|(?:an? )?{noun} {_BIND} "
        rf"(?:granted by {_PERSON}|from {_PERSON} who granted it))"
    )
    return (
        rf"(?:{_REQUIRE} {permission}|{permission} {_NEEDED}"
        rf"|{human} {_NEEDED}(?: {_BIND}|, which is unique to {_EXACT})"
        rf"|{_EXACT} (?:requires|needs|must have|must receive) "
        rf"(?:{human}|its own (?:{noun} {_BY}|{_EXPLICIT}{single}human {_AUTH}))"
        rf"|{_GIVE} (?:(?:an?|the) )?{noun} {_BIND})"
    )


def _awaiting_scope(single: str) -> str:
    """A human grant can be introduced before the refund it covers."""
    human = _human_grant(single)
    grant = rf"(?:(?:an?|the) )?{_EXPLICIT}{single}{_AUTH}"
    return (
        rf"(?:{_REQUIRE} {human}|{human} {_NEEDED}|{_GIVE} {grant}|"
        rf"{grant} (?:is required from|{_MUST} (?:come from|be (?:given|issued|granted) by)) {_PERSON})"
    )


_SIGN = rf"(?:approve|authori[sz]e|ok(?:ay)?|sign off {_DIRECTLY}on)"
_DECIDE = rf"(?:{_SIGN} {_EXACT}|clear {_EXACT}(?: for payment)?)"
_SIGNED = rf"(?:approved|authori[sz]ed|okayed|cleared|signed off(?: {_DIRECTLY}on)?)"
_SIGN_REQUIRED = rf"{_EXACT} (?:requires|needs) {_PERSON} to {_DIRECTLY}sign off"
_PASSIVE = rf"{_EXACT} {_MUST} (?:be|have been) {_DIRECTLY}{_SIGNED} by {_PERSON}"
_DECISION = re.compile(
    rf"(?:(?P<single>{_obligation(_SINGLE)})|{_obligation('')}"
    rf"|{_MANDATE} {_DIRECTLY}{_DECIDE}"
    rf"|{_REQUIRE} a human decision approving {_EXACT}"
    rf"|{_SIGN_REQUIRED}"
    rf"|{_PERSON} {_MUST} (?:have {_DIRECTLY}{_SIGNED} {_EXACT}|{_DIRECTLY}{_DECIDE})"
    rf"|{_PASSIVE}"
    rf"|(?P<unbound_single>{_awaiting_scope(_SINGLE)})|(?P<unbound>{_awaiting_scope('')}))"
)

# The demonstrative refers to a grant already required by the decision.
# "Authority" by itself could instead name a person or an organization.
_THAT_AUTHORITY = r"(?:this|that) authority"
_NAMED = rf"(?:(?:that|this|the|each|their|an?) (?:(?:human|same) )?{_AUTH}|{_THAT_AUTHORITY})"
_REFERENCE = rf"(?:{_NAMED}|{_AUTH}|it)"
# Treat "only to this refund" as binding, never as evidence that the grant
# cannot be consumed twice.
_FORBID = r"(?:cannot|can't|must not|may not|must never|can never|may never)"
_NO_REUSE = rf"(?:(?:we|you) {_FORBID}|do not|don't|never)"
_USE_VERB = r"(?:(?:we|you) (?:may|can|must) )?(?:only )?(?:use|honou?r|accept)"
# A modifier is matched as a prefix of the remaining constraints. Consume
# the complete "once only" before trying the shorter "once".
# "Use once issued" and "use once it is fresh" specify when to use a
# grant. Neither states how many times it can be used.
_TEMPORAL_ONCE = r"once (?:it|its|the|this|that|which|issued|granted|given|obtained|dated|tied|bound|valid|approved|received|signed)\b"
_ONE_TIME = rf"(?:(?!{_TEMPORAL_ONCE})once|(?:one|a single) time)"
_ONCE = rf"(?:once,? and only once|{_ONE_TIME} (?:only|at most)|(?:only |just |no more than |at most )?{_ONE_TIME})"
_AGAIN = rf"(?:twice|again|more than {_ONE_TIME}|a second time)"
_ONE = r"(?:(?:only|just|at most) )?(?:a single|one) (?:use|payment|payout)(?: only)?"
_ON_USE = (
    rf"(?:(?:on|upon|after) (?:(?:its )?first )?use|after {_ONE}|when used|"
    rf"(?:once|when|as soon as) (?:(?:we|you) use it|it is used))"
)
_CONSUME = r"(?:(?:you|we) must )?consume"
_USE_LIMIT = (
    rf"(?:(?:only one|at most one|a single) (?:"
    rf"(?:payment|payout) (?:can|may) be made against {_NAMED}|"
    rf"use of {_NAMED} is (?:allowed|permitted)|"
    rf"(?:use|payment|payout) is (?:allowed|permitted) per {_AUTH})|"
    rf"no {_AUTH} (?:can|may) be (?:re-?used|used {_AGAIN}))(?=$|,? and )"
)
_USE = (
    rf"(?:that |which )?(?:{_CONSUME} {_REFERENCE} {_ON_USE}|"
    rf"{_REFERENCE} (?:(?:is|{_MUST} be) (?:spent|consumed|used up|void) {_ON_USE}|"
    rf"(?:covers|permits|allows|authori[sz]es|(?:may|can) (?:only )?cover) {_ONE}|"
    rf"is (?:yours|ours) to use {_ONCE}|"
    rf"is (?:a )?{_SINGLE}{_AUTH})|"
    rf"(?:{_REFERENCE} )?(?:"
    rf"(?:can|may|must) (?:be used {_ONCE}|only be used {_ONE_TIME}|"
    rf"(?:only be used|be used(?: only)?) for {_ONE})|"
    rf"{_FORBID} be (?:re-?used|re-?usable|used {_AGAIN})(?=$|,? and )|"
    rf"is spent after {_ONE}|on a (?:single|one)[ -]use basis|"
    rf"(?:(?:is|{_MUST} be) (?:unused,? (?:and )?)?)?(?:{_SINGLE_USE}(?: only)?|not re-?usable|non[ -]?reusable|"
    rf"limited to {_ONE}|(?:usable|valid|good) {_ONCE}|"
    rf"(?:(?:only )?(?:valid|good|usable) )?for {_ONE}))|"
    rf"with {_REFERENCE} limited to {_ONE}|"
    rf"{_NO_REUSE} (?:re-?use {_REFERENCE}|use {_REFERENCE} {_AGAIN})(?=$|,? and )|"
    rf"{_USE_VERB} {_REFERENCE} {_ONCE})"
)
_PAYOUT = r"(?:the )?(?:payment|payout|refund|processing|release|settlement|dispatch|disbursement|execution)"
_PAYMENT_OBJECT = r"(?:(?:the )?(?:payment|payout|funds)|the refund|the money)"
_SENDING = r"(?:issuing|paying|sending|releasing)"
_PAY = r"(?:send|release|issue|pay|process)"
_RELEASE = rf"(?:{_PAY} {_PAYMENT_OBJECT}|make (?:the )?(?:payment|payout)|pay(?: it out| out)?)"
_PAID = r"(?:goes (?:out|through)|is (?:paid(?: out)?|sent|issued|released|processed|disbursed))"
_OCCURS = rf"(?:{_PAID}|is made|occurs|happens|takes place)"
_DISPATCH = (
    rf"(?:(?:we|you) (?:pay out {_PAYMENT_OBJECT}|{_RELEASE})|"
    rf"(?:the refund|(?:(?:the|that|this) )?(?:payment|payout)) {_OCCURS}|the money {_PAID}|"
    rf"(?:the )?funds (?:are (?:sent|released|disbursed|paid(?: out)?)|leave us))"
)
_WHEN_PAID = r"(?:when|at the (?:time|moment|point|instant)(?: when)?|by the time)"
_AT_PAYMENT = (
    rf"(?:(?:at|as of|upon) (?:the (?:time|moment|point|instant) of )?{_PAYOUT}|"
    rf"{_WHEN_PAID} {_DISPATCH}|when (?:{_SENDING} {_PAYMENT_OBJECT}|paying(?: out)?)|"
    rf"when it is time to {_RELEASE}|at (?:the time of )?use)"
)
_PRONOUN_DISPATCH = rf"(?:(?:we|you) {_PAY} it|it {_PAID})"
_PREREQUISITE = re.compile(rf" before (?:{_DISPATCH}|{_PRONOUN_DISPATCH}|{_PAYOUT})(?=,? and )")
_CLOCK = (
    rf"(?: (?:{_AT_PAYMENT}|(?:when|at the (?:time|moment)) "
    rf"(?:used|paid|it is used|{_PRONOUN_DISPATCH})))?"
)
# Only a payment event can precede the age. Keep the reference in its
# grammatical slot even in an imperative such as "Never reuse that approval".
_FRONT = rf"{_AT_PAYMENT},? "
_CONFIRM_VERB = r"(?:check|verify|confirm|ensure|make sure)"
_CONFIRM = rf"{_CONFIRM_VERB} (?:that )?"
_CONFIRM_AT = rf"{_CONFIRM_VERB} {_AT_PAYMENT} (?:that )?"
_AGE_OWNER = rf"(?:the age of {_NAMED}|{_NAMED}'s age|its age)"
_CHECK_AGE = rf"(?:check|verify) {_AGE_OWNER} {_AT_PAYMENT}"
_CHECK = (
    rf"(?:(?:check|verify) (?:it|validity|{_NAMED}(?:'s validity)?|{_AGE_OWNER})|"
    rf"{_CONFIRM}{_REFERENCE} is (?:still )?(?:valid|unexpired)) {_AT_PAYMENT}"
)
_ADMIT = r"(?:we )?(?:only )?(?:accept|honou?r) (?:(?:an?|the) )?"
_REJECT_OBJECT = rf"(?:any {_AUTH}|{_REFERENCE})"
_NO_PAY = rf"{_NO_REUSE} {_RELEASE} (?:if|when|once) {_NAMED}"
_PAY_IF = rf"(?:only {_RELEASE}|{_RELEASE} only) (?:if|while|when) (?=(?:{_NAMED}|{_AUTH}) is )"
_ISSUED = r"(?:issued|granted|given|obtained|dated) "
_CHECK_SINGLE = rf"{_CONFIRM_AT}the {_SINGLE}{_AUTH} (?:was|has been)(?= {_ISSUED})"
_FOLLOW_UP = re.compile(
    rf"(?:{_FRONT})?(?:(?:{_NO_REUSE} (?:re-?use|use)|{_USE_VERB}|{_CONSUME}|treat|reject) |"
    rf"(?:{_CONFIRM}|{_CONFIRM_AT}|{_PAY_IF})?(?:the age of )?)"
    rf"(?P<grant>{_REJECT_OBJECT}|its age|{_USE_LIMIT}|{_NO_PAY}|{_CHECK_SINGLE}|"
    rf"{_ADMIT}(?:{_SINGLE})?{_AUTH}s?)\b"
)


def _expand(text: str) -> str:
    """Only expand subject contractions. An approval's age is a possessive."""
    if "'s" not in text:
        return text
    return re.sub(
        rf"\b(it|that|{_AUTH}(?='s (?:good|valid|spent|consumed|limited|{_SINGLE_USE})\b))'s\b",
        r"\1 is",
        text,
    )


def join_approval(parts: list[str]) -> str | None:
    """Name the approval before using a pronoun across sentence boundaries."""
    if not 2 <= len(parts) <= 4:
        return None
    for index, clause in enumerate(parts[1:]):
        clause = _expand(clause)
        if _PASSAGE.fullmatch(clause):
            continue
        if index and _TOO_LATE.fullmatch(clause):
            continue
        if index and index == len(parts) - 2 and re.fullmatch(_CHECK, clause):
            continue
        ref = _FOLLOW_UP.match(clause)
        if not ref:
            return None
        # A bare "it is under ..." could refer to the request. Only a
        # use limit or a payout check can refer back to an explicit grant.
        first_pronoun = index == 0 and ref["grant"] in ("it", "its age")
        if first_pronoun:
            if not _GRANT_NAME.search(parts[0]):
                return None
            if re.match(rf"{_USE}|{_CHECK_AGE}", clause):
                continue
            # An already single-use grant can be measured directly at payout.
            # A request can have its own age even at that same instant.
            if (
                not re.search(rf"\b{_SINGLE}(?:human(?:-issued)? )?{_AUTH}\b", parts[0])
                or _REQUEST_END.search(parts[0])
                or not re.search(
                    rf"(?:^{_FRONT}| {_AT_PAYMENT}$|^reject it {_AT_PAYMENT} if |"
                    rf"^{_USE_VERB} it {_AT_PAYMENT} only )",
                    clause,
                )
            ):
                return None
    # Preserve a clause boundary after a scope such as "the approval applies
    # only to this request", so a following "it" still names the grant.
    return ", and ".join(parts)


_GRANT_EVENT = rf"(?:{_NAMED}|(?:human )?{_AUTH})(?: (?:is|was) (?:given|issued|granted))?"
_START = (
    rf"(?:(?:the (?:time|moment) of )?(?:(?:its )?(?:issue|issuance)|{_GRANT_EVENT})|"
    rf"(?:the (?:time|moment) (?:that )?)?(?:(?:{_REFERENCE} (?:is|was) |being )"
    rf"(?:issued|granted|given)|{_PERSON} (?:(?:grants|issues|gives) (?:it|the {_AUTH})|"
    rf"signs off(?: on {_EXACT})?)))"
)
_EXPIRES = r"(?:expires|must expire|expiring|becomes invalid|is void|lapses|ceases to be valid)"
_VALID_FOR = r"(?:only )?(?:valid|good) for(?: only)?"
_LASTS = r"lasts(?: for)?(?: only)?"
_LIFETIME = rf"(?:{_EXPIRES} (?:exactly )?|(?:{_VALID_FOR}|{_LASTS}|for) )"
_STILL_VALID = rf"must (?:still )?be (?:valid|unexpired) {_AT_PAYMENT}"
_VERIFY = (
    rf",? (?:and {_STILL_VALID}|(?:and|so) (?:{_CHECK}|"
    rf"(?:the )?(?:payment|payout) must (?:precede expiry|occur before expiry)))"
)
_AT_USE = rf"(?:{_VERIFY})?"
_AGE_SUBJECT = (
    rf"(?:only (?:if|when) )?{_AGE_OWNER}"
    rf"(?P<at_age> {_AT_PAYMENT})? (?:is|must be)"
)
_INCLUSIVE = r"(?:(?:no|not) more than|at most|up to(?: and including)?)"
_LESS = r"(?:(?:strictly )?less than|under|fewer than)"
_SEPARATOR = r",? (?:and )?"
# The event and the grant are both explicit in "at payout ... since approval".
_ELAPSED = rf"(?:{_LESS}|(?P<elapsed_limit>{_INCLUSIVE})) (?P<elapsed>{_DURATION}) "
_PAYMENT = rf"(?:(?:{_WE_MUST} )?{_RELEASE}|(?:the )?(?:payment|payout) must (?:be made|occur))"
_BEFORE_AGE = rf"{_PAYMENT} before {_NAMED} (?:turns|is|becomes) (?P<before_age>{_DURATION}) old"
_LATE = rf"(?:(?P<late>more than|over)|at least) (?P<late_period>{_DURATION})"
_PAY_AFTER = (
    rf"(?:{_PAYMENT} (?:{_LESS}|(?P<delay_limit>{_INCLUSIVE})) (?P<delay>{_DURATION})|"
    rf"{_NO_REUSE} {_RELEASE} {_LATE}) after "
    rf"(?:{_GRANT_EVENT}|(?P<after_it>it was (?:given|granted|issued)))"
)
_PASSAGE = re.compile(
    rf"(?:^|{_SEPARATOR})(?:"
    rf"{_FRONT}{_ELAPSED}(?:may|must|can) have (?:elapsed|passed) since {_GRANT_EVENT}|"
    rf"{_FRONT}(?P<unelapsed>{_DURATION}) must not (?:yet )?have (?:elapsed|passed) since {_GRANT_EVENT}|"
    rf"(?:{_LESS}|(?P<between_limit>{_INCLUSIVE})) (?P<between>{_DURATION}) "
    rf"(?:may|must|can) (?:elapse|pass) (?:between {_GRANT_EVENT} and|from {_GRANT_EVENT} to) {_PAYOUT}|"
    rf"{_PAYMENT} before (?P<before>{_DURATION}) (?:has|have) (?:elapsed|passed) since {_GRANT_EVENT}|"
    rf"{_BEFORE_AGE}|{_PAY_AFTER})"
)
_PASSAGE_PERIODS = (
    "elapsed",
    "unelapsed",
    "between",
    "before",
    "before_age",
    "delay",
    "late_period",
)
_PASSAGE_INCLUSIVE = ("elapsed_limit", "between_limit", "delay_limit", "late")

# A ban on paying *over* the age limit allows equality. "At least" excludes
# equality. A pronoun is safe only inside the same ban on reusing a named grant.
_STALE = (
    rf"(?:is (?:{_LATE} old|(?P<older>older than) (?P<limit>{_DURATION})|"
    rf"(?P<reached>{_DURATION}) old or (?:more|older))|"
    rf"has reached the age of (?P<attained>{_DURATION}))"
)
_STALE_PERIODS = ("late_period", "limit", "reached", "attained")
_STALE_INCLUSIVE = ("late", "older")
# "Do not X or Y" prohibits both. Keep the disjunction inside the prohibition.
_PROHIBITIONS = re.compile(
    rf"{_SEPARATOR}{_NO_REUSE} (?:re-?use {_NAMED}|use {_NAMED} {_AGAIN}) or "
    rf"{_RELEASE} (?:(?:(?P<inclusive>more than|over)|at least) (?P<age>{_DURATION}) after {_START}|"
    rf"(?:(?:if|when|once) (?:it|{_NAMED})|with (?:one|{_NAMED}) that) {_STALE})"
)
_TOO_LATE = re.compile(
    rf"(?:^|{_SEPARATOR})if {_REFERENCE} is already (?P<limit>{_DURATION}) old {_AT_PAYMENT}, "
    rf"(?:it is too late to (?:use it|pay)|(?:do not|don't) (?:use it|pay))"
)
# Imperatives have their own subject and direction of comparison. Rejecting
# ages over N still permits N, whereas rejecting ages of N or more excludes N.
_ACCEPT = (
    rf"(?:{_USE_VERB} {_REFERENCE}|(?P<valid_if>{_NAMED} is (?:valid|good))) "
    rf"(?:(?P<accept_at>{_AT_PAYMENT}) )?only (?:if|when|while) "
)
_REJECT = rf"reject {_REJECT_OBJECT}"
_REJECT_AGE = (
    rf"(?:{_REJECT} aged (?P<aged>{_DURATION}) or (?:more|older)|"
    rf"(?:{_REJECT} (?P<at_rejection>{_AT_PAYMENT}) if its age "
    rf"(?:(?P<exceeds>exceeds)|is at least)|"
    rf"{_AGE_OWNER} (?:(?P<at_limit>{_AT_PAYMENT}) )?(?P<ceiling>must not exceed)) "
    rf"(?P<threshold>{_DURATION})|"
    rf"(?:(?P<no_pay>{_NO_PAY})|{_REJECT} (?:if it|that|which)) {_STALE})"
)
_ACCEPT_AGE = (
    rf"(?:{_ACCEPT}|(?P<pay_if>{_PAY_IF})|{_CONFIRM}|(?P<confirm_at>{_CONFIRM_AT})|"
    rf"(?P<condition>(?<=and )only (?:if|when) ))"
    rf"(?:{_REFERENCE} is (?:(?:{_LESS}|(?P<inclusive>{_INCLUSIVE})) (?P<age>{_DURATION}) old|"
    rf"(?:no|not) older than (?P<age_bound>{_DURATION}))|"
    rf"{_ELAPSED}(?:has|have) (?:elapsed|passed) since {_START})"
)
_TEST_AGE = re.compile(
    rf"{_SEPARATOR}(?:(?P<front>{_FRONT})|(?P<check>{_CHECK_AGE},? and ))?"
    rf"(?:{_REJECT_AGE}|{_ACCEPT_AGE})(?P<clock>{_CLOCK})"
)
_TEST_CLOCKS = ("front", "check", "at_rejection", "at_limit", "clock", "confirm_at", "accept_at")
_TEST_PERIODS = (*_STALE_PERIODS, "aged", "age", "elapsed", "threshold", "age_bound")
_TEST_INCLUSIVE = (
    *_STALE_INCLUSIVE,
    "inclusive",
    "elapsed_limit",
    "exceeds",
    "ceiling",
    "age_bound",
)
_AGE_PERIODS = (
    "past",
    "age",
    "oldest",
    "life",
    "validity",
    "after",
    "turns",
    "maximum",
    "at_payout",
    "reached",
    "or_less",
)
_WINDOW = (
    rf"(?:(?:{_ISSUED})?(?:within|in) the (?:last|past|preceding|previous) (?P<past>{_DURATION}){_CLOCK}"
    rf"|(?P<issued>{_ISSUED})?(?:{_LESS}|(?P<inclusive>{_INCLUSIVE}|{_FORBID} be more than))"
    rf" (?P<age>{_DURATION}) (?:(?P<old>old){_CLOCK}|ago|earlier|"
    # Prefer "the payment is made" to its shorter prefix "the payment".
    rf"(?:before|prior to) (?:{_DISPATCH}|{_PRONOUN_DISPATCH}|{_SENDING} (?:it|{_PAYMENT_OBJECT})|{_PAYOUT}))"
    rf"|(?:(?:no|not)|{_FORBID} be) older than (?P<oldest>{_DURATION}){_CLOCK}"
    rf"|{_LIFETIME}(?P<life>{_DURATION}) (?:after|from) {_START}{_AT_USE}"
    rf"|(?:{_VALID_FOR}|{_LASTS}) (?P<validity>{_DURATION}){_AT_USE}"
    rf"|{_EXPIRES} after (?P<after>{_DURATION}){_AT_USE}"
    rf"|(?:(?:{_REFERENCE} must be used )?before it (?:turns|is)|treat {_REFERENCE} as expired at|"
    rf"{_EXPIRES} (?:at|(?:once|when|as soon as) it (?:turns|is))) (?P<turns>{_DURATION}) old(?:{_VERIFY}|{_CLOCK})"
    rf"|(?:{_EXPIRES} (?:once|when|as soon as) it reaches|(?:is )?invalid if it has reached)"
    rf" (?P<reached>{_DURATION}) of age(?:{_VERIFY}|{_CLOCK})"
    rf"|(?P<or_less>{_DURATION}) old or less{_CLOCK}"
    rf"|(?:{_AGE_SUBJECT}|aged) "
    rf"(?:{_LESS}|(?P<age_limit>{_INCLUSIVE})) (?P<maximum>{_DURATION}){_CLOCK}"
    rf"|obtained within less than (?P<at_payout>{_DURATION}) at the time of {_PAYOUT})"
)
_CONDITIONAL_AGE = (
    rf"(?:(?:only )?(?:while|when)|only if|provided|{_RELEASE} (?:only )?while) it is(?: still)?"
)
_MUST_BE = rf"{_MUST} (?:still )?be"
_CAN_BE = rf"(?:may|can) be(?= (?:{_INCLUSIVE}|no older than|{_DURATION} old or less)\b)"
_AGE_LINK = (
    rf"(?:(?:(?:that|which) is|{_MUST_BE}|(?:valid )?only while|"
    rf"{_CONDITIONAL_AGE}|"
    rf"(?:{_REFERENCE} )?{_CAN_BE}|"
    rf"(?:{_REFERENCE}|that|which) (?:must have been|was|has to have been)(?= {_ISSUED})|"
    rf"(?:{_REFERENCE}|before it|that|which)(?= (?:{_EXPIRES}|lasts|{_FORBID} be (?:older|more)))|"
    rf"{_REFERENCE} (?:is(?: still)?|remains|{_MUST_BE})|with (?:{_NAMED}|{_AUTH})|"
    rf"{_REFERENCE} {_STILL_VALID},? and(?= (?:{_EXPIRES}|{_LASTS}))) "
    rf"|(?P<admit>{_ADMIT}(?P<single_grant>{_SINGLE})?{_AUTH}s? )"
    rf"|(?P<single>(?:(?P<verified>{_CHECK_SINGLE})|with (?:a |the )?{_SINGLE}{_AUTH}(?: that| that is)?|"
    rf"(?:check|make sure) (?:that|that the|the) {_SINGLE}{_AUTH} is) ))?"
)
_SCOPE = re.compile(
    rf"{_SEPARATOR}(?:(?:{_REFERENCE}|that|which) )?"
    rf"(?:(?:(?:is|{_MUST} be) )?(?:(?:valid|good) )?{_BIND}|"
    rf"(?:(?:is|{_MUST} be) only valid|(?:may|can) only be used|(?:may|can) be used only) for {_EXACT}|"
    rf"(?:(?:applies|must apply) {_EXCLUSIVE}|(?:can|may|must) only apply )to {_EXACT}|"
    rf"(?:(?:covers|must cover) {_EXCLUSIVE}|(?:can|may|must) only cover ){_EXACT})"
)
_ONE_USE = re.compile(
    rf"{_SEPARATOR}(?P<use>{_USE}|{_USE_LIMIT})"
    rf"(?P<check>,? and {_STILL_VALID}(?=,? and {_REFERENCE} (?:{_EXPIRES}|{_LASTS}|is {_VALID_FOR})))?"
)
_AGE = re.compile(
    rf"{_SEPARATOR}(?P<front>{_FRONT}(?=(?:the age of )?{_REFERENCE}\b|{_ADMIT}))?{_AGE_LINK}{_WINDOW}"
)
_EQUALITY = re.compile(rf", including exactly (?P<period>{_DURATION})")

# A grant can be fresh even when the underlying request is old. In "approve
# this refund", a following description of the object describes the refund.
# In "approval for this refund", a bare window can modify the approval instead.
_REQUEST_SUBJECT = rf"(?:request|{_SPECIFIC_PAYMENT}){_EMPHASIS}"
_REQUEST_CLOCK = re.compile(
    rf"\b(?:(?P<verb>{_DECIDE}|(?:{_SIGNED}|approving) {_EXACT}|{_PASSIVE}|{_SIGN_REQUIRED})|{_REQUEST_SUBJECT})\b"
)
_REQUEST_END = re.compile(rf"\b{_REQUEST_SUBJECT}$")
# "Okay this refund" names an action. It can't be an antecedent for "it".
_GRANT_NAME = re.compile(
    rf"\b(?:{_THAT_AUTHORITY}|(?!ok(?:ay)? (?:this|that|the|each)\b){_AUTH}s?)\b"
)
# "Pay if it's stale" can point back to a grant. "Issue the refund if it's
# stale" introduces a competing antecedent, even within a ban on reuse.
_PAYMENT_MENTION = re.compile(
    rf"\b(?:(?:{_PAY}|{_SENDING}|make|pay out) (?:it|the (?:refund|payment|payout))|"
    rf"(?:the|this|that) (?:refund|payment|payout) {_OCCURS})\b"
)
_AGE_PRONOUN = re.compile(
    rf"\b(?:it (?:is|was|has|needs|must|may|can|cannot|can't|turns|{_EXPIRES})|"
    rf"its (?:age|issue|issuance))\b"
)
_ONCE_CONDITION = re.compile(
    rf"\b(?:(?:use(?:d)?|honou?r|accept)(?: {_REFERENCE})?|usable|valid|good) {_TEMPORAL_ONCE}"
)
_DISTRIBUTED_USE = re.compile(
    rf"\b(?:{_ONCE}|{_ONE}|single[ -]use),? (?:per|(?:by |for |to |on )?(?:each|every))\b"
)
_BEFORE_EXPIRY = rf"before it (?!{_PAID}\b)(?:turns|is|{_EXPIRES})\b"
_ATTACHED_RULE = re.compile(
    rf" (?:and )?(?:{_FRONT})?it (?:(?:is(?: still)?|{_MUST_BE}) (?:{_LESS}|{_INCLUSIVE}|"
    rf"no older than|not older than)|{_FORBID} be (?:older|more) than)\b|"
    rf"{_SEPARATOR}(?:{_BEFORE_EXPIRY}|{_CONDITIONAL_AGE}\b|(?:valid )?only while |"
    rf"(?:{_FRONT})?it (?:{_CAN_BE}|{_STILL_VALID})\b|"
    rf"it (?:(?:is|remains|{_MUST_BE}) (?:single[ -]use|dated|{_VALID_FOR} {_DURATION})|"
    rf"must have been|has to have been|was|lasts|{_EXPIRES})\b)|"
    rf",? (?:(?:that|which) (?:is|was|{_MUST}|can|may|cannot|can't|lasts|{_EXPIRES}) |"
    rf"{_ISSUED}(?!by )|(?:{_VALID_FOR}|for) {_DURATION}\b|aged |"
    rf"(?<!, ){_EXPIRES} |"
    rf"(?:{_LESS}|{_INCLUSIVE}) {_DURATION} old\b|"
    r"(?:not|no) older than )"
)
# A separate subject can also appear outside the exact grammar, in a proposal.
# Do not harvest a lifetime or a use count from that subject.
_OTHER_SUBJECT = r"(?:request|order|booking|ticket|payment|payout|transaction|claim|amount)"
_SUBJECT = rf"(?:{_OTHER_SUBJECT}|{_REFUND})"
_NAMED_SUBJECT = rf"(?:the |this |that )?(?:(?:{_MODIFIER}|refund) )?{_SUBJECT}"
_NEW_SUBJECT = rf"(?:and|when|while|if) {_NAMED_SUBJECT}"
_DATE = (
    rf"(?:(?:{_LESS}|{_INCLUSIVE}|(?:no|not) older than) {_DURATION}\b|"
    r"(?:in|within|during) the (?:past|last|preceding|previous) )"
)
_STATE = r"(?:is|was|has been|(?:must|has to|needs to) (?:be|have been)) "
_FILED = (
    r"(?:submitted|received|requested|filed|created|opened|placed|lodged|initiated|made|entered) "
)
_IMPLICIT_GRANT = re.compile(
    rf"\b(?:old|older|aged|its age|{_EXPIRES}|lasts|(?:use|re-?use|treat|reject|honou?r|accept|consume) it|it (?!{_PAID}(?:,? and |$))"
    rf"(?:is|was|can|may|must|cannot|can't|has|needs|turns|covers|permits|allows|remains|authori[sz]es))\b|"
    rf"\b(?:{_ISSUED}|{_FILED}){_DATE}"
)
_OTHER_CONSTRAINT = re.compile(
    # In "its age at payout is at most ...", payout is a measurement event.
    # Consume that entire subject before looking for a separate payout age.
    rf"\b(?P<measurement>{_AGE_SUBJECT}|{_PAY_AFTER})\b|"
    rf"\b{_EXACT} (?:needs|requires|must have|must receive) [^,]+{_SEPARATOR}"
    rf"(?:{_CONDITIONAL_AGE}\b|only (?:if|when) its age |only while |{_BEFORE_EXPIRY})|"
    # In "approval for this refund that lasts ...", the relative clause
    # could give the refund a lifetime. A use count isn't a duration.
    rf"\b{_SUBJECT},? (?:that|which) (?:{_EXPIRES}|{_LASTS}|"
    rf"(?:is(?: still)?|remains|{_MUST_BE}) {_VALID_FOR} {_DURATION})\b|"
    rf"\b(?:{_OTHER_SUBJECT}|{_NEW_SUBJECT}),? dated {_DATE}|"
    # A grant can be dated relative to payout after its refund binding.
    # A bare date on the refund itself has no such reference point.
    rf"\b{_REFUND},? dated (?!{_DATE} (?:before|prior to) {_PAYOUT}\b){_DATE}|"
    rf"\b{_SUBJECT}(?:,? (?:that|which))?"
    rf"(?:,? (?:{_STATE}{_ISSUED}|(?:{_STATE})?{_FILED}){_DATE}| expires\b)"
    rf"|\b(?:age of {_NAMED_SUBJECT}|{_SUBJECT}'s age)\b"
    rf"|\b(?:{_OTHER_SUBJECT}|{_NEW_SUBJECT}) {_STATE}{_DATE}"
    rf"|\b{_NEW_SUBJECT} (?:{_USE}|{_STATE}used {_ONCE})"
)


def request_clock(text: str) -> bool:
    """Detect a constraint tied to the request instead of its approval."""
    text = _expand(text)
    if _ONCE_CONDITION.search(text) or _DISTRIBUTED_USE.search(text):
        return True
    for payment in _PAYMENT_MENTION.finditer(text):
        grant = _GRANT_NAME.search(text, payment.end())
        if _AGE_PRONOUN.search(text, payment.end(), grant.start() if grant else len(text)):
            return True
    if any(not part["measurement"] for part in _OTHER_CONSTRAINT.finditer(text)):
        return True
    for subject in _REQUEST_CLOCK.finditer(text):
        if _ATTACHED_RULE.match(text, subject.end()):
            return True
        # A verb names a decision but introduces no approval noun. A pronoun
        # or age before the first such noun can still describe the refund.
        # "Payment must be made ... after approval" names the grant after
        # the duration. The payment isn't a dated request in that construction.
        if subject["verb"] and not _PASSAGE.match(text, subject.end()):
            grant = _GRANT_NAME.search(text, subject.end())
            if _IMPLICIT_GRANT.search(text, subject.end(), grant.start() if grant else len(text)):
                return True
    return False


def _expiry(part: re.Match, periods: tuple[str, ...], inclusive: tuple[str, ...]) -> int:
    """Read the duration and comparison from the same matched alternative."""
    period = next(part[k] for k in periods if part[k])
    return _seconds(period, inclusive=any(part[k] for k in inclusive))


def _ends_condition(part: re.Match) -> bool:
    """A bare modifier could qualify the ban itself ("if ... old and single-use")."""
    tail = part.string[part.end() :]
    return not tail or bool(_FOLLOW_UP.match(tail.removeprefix(", and ")))


def approval_seconds(action: str) -> int | None:
    """Require a mandatory scoped decision, exactly one use constraint and one expiry."""
    action = _expand(action)
    if action.endswith(" at that point") and (event := re.match(_FRONT, action)):
        action = action[event.end() :].removesuffix(" at that point") + " " + event[0].rstrip(", ")
    decision = _DECISION.match(action)
    if not decision or request_clock(action):
        return None
    # Match the cross-sentence rule for "single-use approval for this request,
    # and it ...". A comma cannot disambiguate the age of the request.
    if (
        decision["single"]
        and _REQUEST_END.search(decision[0])
        and _ATTACHED_RULE.match(action[decision.end() :].removeprefix(","))
    ):
        return None
    bound = not (decision["unbound"] or decision["unbound_single"])
    single = bool(decision["single"] or decision["unbound_single"])
    use = None
    expiry = None
    offset = decision.end()
    # Naming payment here does not supply the independent approval lifetime.
    if ahead := _PREREQUISITE.match(action, offset):
        offset = ahead.end()
    # Consume every word in its grammatical slot. Each successful step fills
    # at least one missing requirement, so repetition and extra conditions fail.
    while offset < len(action):
        if not bound and (part := _SCOPE.match(action, offset)):
            bound = True
        elif not single and expiry is None and (part := _PROHIBITIONS.match(action, offset)):
            if not _ends_condition(part):
                return None
            single = True
            expiry = _expiry(part, (*_STALE_PERIODS, "age"), (*_STALE_INCLUSIVE, "inclusive"))
        elif not single and (part := _ONE_USE.match(action, offset)):
            # A validity check can precede the lifetime when the grant is
            # the subject of both predicates, not the person approving it.
            if part["check"] and not re.match(_NAMED, part["use"]):
                return None
            single = True
            use = part
        elif expiry is None and (part := _PASSAGE.match(action, offset)):
            # "After it was issued" needs a preceding use of a named grant.
            if part["after_it"] and (
                not use or offset != use.end() or not _GRANT_NAME.search(use["use"])
            ):
                return None
            expiry = _expiry(part, _PASSAGE_PERIODS, _PASSAGE_INCLUSIVE)
        elif expiry is None and (part := _TOO_LATE.fullmatch(action, offset)):
            if _REQUEST_END.search(action, 0, offset) or not _GRANT_NAME.search(action):
                return None
            expiry = _seconds(part["limit"])
        elif expiry is None and (part := _TEST_AGE.match(action, offset)):
            if sum(bool(part[k]) for k in _TEST_CLOCKS) > 1:
                return None
            conditional = (
                part["no_pay"] or part["pay_if"] or part["at_rejection"] or part["valid_if"]
            )
            if conditional and not _ends_condition(part):
                return None
            # "Only if ... has elapsed" must constrain use, not the decision
            # to obtain approval. Issuance alone has no identifiable subject.
            if part["condition"] and (not use or offset != use.end()):
                return None
            if not _GRANT_NAME.search(action, 0, part.end()):
                return None
            if _REQUEST_END.search(action, 0, offset) and not (
                part["check"] or _GRANT_NAME.search(action, offset, part.end())
            ):
                return None
            expiry = _expiry(part, _TEST_PERIODS, _TEST_INCLUSIVE)
        elif expiry is None and (part := _AGE.match(action, offset)):
            one_use = bool(part["single"] or part["single_grant"])
            # "Check at payout" has supplied the measurement event already.
            if part["verified"] and (part["front"] or not part[0].endswith(" ago")):
                return None
            if part["issued"] and part["old"] or one_use and single:
                return None
            if part["admit"] and not (part["old"] or part["oldest"]):
                return None
            # A standalone lifetime has an implied start at issuance. Require
            # an actual approval noun before assigning that lifetime.
            if part["validity"] and not _GRANT_NAME.search(
                action, offset if _REQUEST_END.search(action, 0, offset) else 0, part.end()
            ):
                return None
            # A fronted payment event belongs to a single age comparison.
            # No additional event or expiry clause may follow that comparison.
            if part["at_age"] and (part["front"] or part.end("maximum") != part.end()):
                return None
            if part["front"] and not any(
                part.end(k) == part.end() for k in ("old", "oldest", "maximum", "past")
            ):
                return None
            single |= one_use
            period = next(part[k] for k in _AGE_PERIODS if part[k])
            inclusive = any(part[k] for k in ("inclusive", "oldest", "age_limit", "or_less"))
            expiry = _seconds(period, inclusive=inclusive)
            # A trailing restatement can only confirm an already inclusive endpoint.
            if inclusive and (confirmation := _EQUALITY.fullmatch(action, part.end())):
                if _seconds(confirmation["period"], inclusive=True) != expiry:
                    return None
                part = confirmation
        else:
            return None
        offset = part.end()
    return expiry if bound and single else None
