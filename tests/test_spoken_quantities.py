"""A change of units must preserve the last payable cent and first expired second."""

import pytest

from src import reading
from src.policy import compile_policy, evaluate, limits, load_artifact
from src.proposal import suggest
from src.quantities import _cents, _seconds


def source(amount="99.95 USD", window="within the last 1 min 30 sec"):
    return (
        "Agents may refund at most a hundred US dollars and a cent in total per order.\n"
        f"If total refunds for an order would exceed {amount}, require one-time human "
        f"approval for that exact refund {window}.\n"
        "Refunds must go only to the original payment method."
    )


@pytest.mark.parametrize(
    ("amount", "cents"),
    [
        ("a cent", 1),
        ("a dollar and a cent", 101),
        ("a US dollar and twenty-five cents", 125),
        ("US$20.09", 2009),
        ("$ 24.01", 2401),
        ("$38.7 USD", 3870),
        ("ninety-nine USD", 9900),
        ("a hundred dollars", 10000),
    ],
)
def test_price_and_currency_are_read_as_one_amount(amount, cents):
    assert _cents(amount.lower()) == cents
    assert limits(compile_policy(source(amount))) == (10001, cents, 90)


@pytest.mark.parametrize(
    ("age", "seconds"),
    [
        ("a quarter of a minute", 15),
        ("half a minute", 30),
        ("three quarters of a minute", 45),
        ("a minute and a half", 90),
        ("one and a half minutes", 90),
        ("2 minutes and a half", 150),
        ("a quarter-hour", 900),
        ("a half hour", 1800),
        ("three-quarters of an hour", 2700),
        ("1hr 15min", 4500),
        ("one and a half hours", 5400),
        ("a hundred and two minutes", 6120),
        ("two hrs and nine mins", 7740),
        ("1439 min 59 secs", 86399),
    ],
)
def test_elapsed_time_and_first_expired_second(age, seconds):
    text = source(window=f"no more than {age} old")
    policy = load_artifact(compile_policy(text))
    assert _seconds(age) == seconds
    assert limits(policy) == (10001, 9995, seconds + 1)
    assert evaluate(policy, projected_cents=9996, original=True, approval_age=seconds) == []
    assert evaluate(policy, projected_cents=9996, original=True, approval_age=seconds + 1) == [
        "REVIEW"
    ]
    assert suggest(text)["draft"] == text


def test_repeated_age_can_use_different_units_if_equal():
    text = source(window="no more than a minute and a half old, including exactly 1min 30sec")
    labels = {
        "rules": ["cap", "review", "route"],
        "cap": "inclusive",
        "review": "above",
        "age": "at_most",
        "total": "paid",
    }
    assert reading.interpret(text, labels)["check"]["expires_at_second"] == 91
    with pytest.raises(ValueError):
        reading.interpret(text.replace("30sec", "31sec"), labels)


@pytest.mark.parametrize(
    "amount",
    [
        "01 USD",
        "2.345 USD",
        "a hundred US dollar",
        "a dollar and two cent",
        "1.99 US dollars and a cent",
        "25 CAD",
        "$2 EUR",
        "US$1,000",
        "1,000 USD",
    ],
)
def test_invalid_price_cannot_be_read_as_a_smaller_substring(amount):
    with pytest.raises(ValueError):
        _cents(amount.lower())
    with pytest.raises(ValueError):
        compile_policy(source(amount))


@pytest.mark.parametrize(
    "age",
    [
        "a second and a half",
        "one and a half minute",
        "one minutes and a half",
        "a half second",
        "1 mins",
        "5 m",
        "1 min 60 sec",
        "1 min and 2 hrs",
        "1hr or 15min",
        "a minute and a half and 10 seconds",
        "24 hours and a half",
        "24hr 1sec",
    ],
)
def test_reject_unrepresentable_ages_and_inconsistent_units(age):
    with pytest.raises(ValueError):
        _seconds(age)
    for reader in (compile_policy, suggest):
        with pytest.raises(ValueError):
            reader(source(window=f"within the last {age}"))
