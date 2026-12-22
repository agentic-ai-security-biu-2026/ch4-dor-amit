"""Parse USD and approval ages for both the exact reader and review drafts."""

import re

# Recognize quantities only in their grammatical slot. Never remove unrecognized words.
_SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ONES = "|".join(_SMALL[1:10])
_UNDER_100 = rf"(?:(?:{'|'.join(_TENS)})(?:[ -](?:{_ONES}))?|{'|'.join(_SMALL[1:])})"
_NUMBER = rf"(?:(?:a|{_ONES}) hundred(?: (?:and )?{_UNDER_100})?|{_UNDER_100}|zero)"
_DIGITS = r"(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?"
_CHANGE = rf"(?:a|[1-9][0-9]?|{_UNDER_100}) cents?"
_SYMBOL = r"(?:us ?)?\$ ?"
_DOLLARS = r"(?:us )?dollars?"
_MONEY = (
    rf"(?:{_SYMBOL}{_DIGITS}(?: usd)?|usd {_DIGITS}|"
    rf"(?:{_DIGITS}|{_NUMBER}|a(?= (?:us )?dollar\b)) (?:usd|{_DOLLARS}(?: and {_CHANGE})?)|"
    rf"{_CHANGE})"
)
_UNITS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
_ABBREVIATIONS = {"sec": "second", "min": "minute", "hr": "hour"}
_UNIT = re.compile(rf"({'|'.join(_UNITS)}|{'|'.join(_ABBREVIATIONS)})(s?)$")
_COUNT = r"[1-9][0-9]{0,4}"
_SHORT = rf"(?:{'|'.join(_ABBREVIATIONS)})s?\b"
_PERIOD = (
    rf"(?:(?:a|one|1) day|(?:half|(?:a quarter|three[ -]quarters) of) (?:an hour|a minute)|"
    rf"(?:a )?(?:half|quarter)[ -](?:hour|minute)|"
    rf"(?:an hour|a minute)(?: and a half)?|a second|{_COUNT}{_SHORT}|"
    rf"(?:{_COUNT}|{_NUMBER}) (?:and a half (?:hours|minutes)|"
    rf"(?:hour|minute)s?(?: and a half)?|seconds?|{_SHORT}))"
)
# Two units normally have a conjunction. A numeric remainder can follow
# directly, as in "1 hr 15 min". Keep "a second" from becoming a rate.
_JOIN = r"(?: and | (?=[1-9]))"
_DURATION = rf"{_PERIOD}(?:{_JOIN}{_PERIOD})?"
_DURATION_PARTS = re.compile(rf"({_PERIOD})(?:{_JOIN}({_PERIOD}))?")

# Allow one US thousands separator only in an explicitly denominated price,
# and only for readings that require review. Never strip commas globally.
_GROUPED_NUMBER = r"[1-9][0-9]{0,2},[0-9]{3}(?:\.[0-9]{1,2})?"
_GROUPED = re.compile(
    rf"(?<![\w.$,+-])(?:(?:{_SYMBOL}|usd ){_GROUPED_NUMBER}|"
    rf"{_GROUPED_NUMBER} (?:us dollars?|usd))(?![\w$]|[.,][0-9])"
)


def ungroup_prices(text: str) -> str:
    return _GROUPED.sub(lambda match: match[0].replace(",", ""), text)


def _integer(words: str) -> int:
    if words.isdigit():
        return int(words)
    total = 0
    for word in words.replace("-", " ").split():
        if word in ("a", "an"):
            total += 1
        elif word == "hundred":
            total *= 100
        elif word in _TENS:
            total += (_TENS.index(word) + 2) * 10
        elif word != "and":
            total += _SMALL.index(word)
    return total


def _cents(money: str) -> int:
    if not re.fullmatch(_MONEY, money):
        raise ValueError("expected one USD amount")
    if money.endswith((" cent", " cents")):
        # The word "and" can also be inside the whole number (one hundred and two).
        whole, _, change = money.rpartition(" and ")
        if "." in whole:
            raise ValueError("specify cents either in the decimal price or as a separate unit")
        number, unit = change.rsplit(" ", 1)
        cents = _integer(number)
        if not 1 <= cents <= 99 or (unit == "cent") != (cents == 1):
            raise ValueError("use 1 cent or 2 to 99 cents with matching units")
        return (_cents(whole) if whole else 0) + cents
    number = re.sub(rf"^(?:{_SYMBOL}|usd )| (?:usd|{_DOLLARS})$", "", money)
    whole, _, fraction = number.partition(".")
    cents = 100 * _integer(whole) + int(fraction.ljust(2, "0"))
    if " dollar" in money and (money.endswith(" dollar") != (cents == 100)):
        raise ValueError("use singular dollar only for exactly one dollar")
    return cents


def _part_seconds(period: str) -> tuple[int, int]:
    """Read one grammatical period and return its length and unit size in seconds."""
    body = period.removesuffix(" and a half")
    unit = _UNIT.search(body)
    name, suffix = unit.groups()
    scale = _UNITS[_ABBREVIATIONS.get(name, name)]
    if body.removeprefix("a ").startswith("half"):
        return scale // 2, scale
    if "quarter" in body:
        return (3 if body.startswith("three") else 1) * scale // 4, scale
    words = body[: unit.start()].rstrip()
    mixed = words.endswith(" and a half")
    count = _integer(words.removesuffix(" and a half"))
    # "A minute and a half" agrees with one. "One and a half minutes"
    # agrees with the mixed number. Abbreviations can omit the plural s.
    single = count == 1 and not mixed
    if (
        count < 1
        or (single and suffix)
        or (not single and not suffix and name not in _ABBREVIATIONS)
    ):
        raise ValueError("use a duration from 1 second to 24 hours with matching units")
    extra = scale // 2 if mixed or body != period else 0
    return count * scale + extra, scale


def _seconds(period: str, *, inclusive: bool = False) -> int:
    """Return the first expired second. 'And' can occur inside a number too."""
    parts = _DURATION_PARTS.fullmatch(period)
    if not parts:
        raise ValueError("expected one approval duration")
    first, second = parts.groups()
    duration, major = _part_seconds(first)
    if second:
        remainder, minor = _part_seconds(second)
        if minor >= major or remainder >= major or " and a half" in period:
            raise ValueError("use a smaller unit and remainder for the second duration")
        duration += remainder
    expiry = duration + int(inclusive)
    if expiry > 86400:
        raise ValueError("approval must expire at or before 24 hours")
    return expiry
