"""The free-text translator runs offline: a scripted model stands in for Claude."""

import json
import subprocess
import sys

import pytest

from src.translate import CACHE, PATTERNS, approve, system_prompt, translate


def scripted(*replies):
    """Fake model that returns each reply in turn and records what it was shown."""
    seen = []

    def llm(system, messages):
        seen.append(list(messages))
        return replies[len(seen) - 1]

    llm.seen = seen
    return llm


def test_prompt_lists_every_compiler_pattern():
    prompt = system_prompt()
    assert "{{PATTERNS}}" not in prompt
    for rule, pattern in PATTERNS.items():
        assert f"- {rule}: `{pattern.pattern}`" in prompt


def test_cached_translations_recompile_offline():
    results = [translate(text) for text in json.loads(CACHE.read_text("utf-8"))]
    assert sorted(r.get("rule", "UNSUPPORTED") for r in results) == [
        "CAP",
        "REQUESTER",
        "REVIEW",
        "ROUTE",
        "UNSUPPORTED",
        "UNSUPPORTED",
    ]


def test_compiler_error_goes_back_to_the_model(tmp_path):
    text = "Refunds go back only to the card the customer used."
    llm = scripted(
        "Refunds go back to the card.", "Agents may refund only to the original payment method."
    )
    result = translate(text, llm, cache=tmp_path / "none.json")
    assert result["rule"] == "ROUTE"
    assert "rejected it: unrecognized refund clause" in llm.seen[1][-1]["content"]


def test_invented_number_is_refused(tmp_path):
    text = "Large refunds need approval."
    guess = (
        "If total refunds for an order would exceed $100, require one-time human approval "
        "for that exact refund within the last 5 minutes."
    )
    result = translate(text, scripted(guess, guess, guess), cache=tmp_path / "none.json")
    assert result["unsupported"].endswith("5, 100 is not in the instruction")


def test_model_can_refuse(tmp_path):
    llm = scripted("UNSUPPORTED: no amount given")
    assert (
        translate("Be careful.", llm, cache=tmp_path / "x.json")["unsupported"] == "no amount given"
    )


@pytest.mark.parametrize(
    ("words", "limit"), [("exceed $100", "above $100.00"), ("be at least $100", "above $99.99")]
)
def test_read_back_comes_from_the_compiled_rule(tmp_path, words, limit):
    clause = (
        f"If total refunds for an order would {words}, require one-time human approval "
        "for that exact refund within the last 2 hours."
    )
    result = translate(
        f"Over 100 dollars needs approval, valid 2 hours ({words}).",
        scripted(clause),
        cache=tmp_path / "x.json",
    )
    assert limit in result["reads"] and "less than 2 hours earlier" in result["reads"]


def test_approved_answer_is_reused_without_a_model(tmp_path):
    cache = tmp_path / "approved.json"
    text = "Each leg gets back at most 90% of what was authorized."
    clause = "Total refunds for each leg must not exceed 90% of its authorized amount."
    approve(translate(text, scripted(clause), cache=cache), cache)
    assert translate(text, cache=cache)["reads"].endswith("at most 90% of its authorized amount.")
    with pytest.raises(LookupError):
        translate("Something new.", cache=cache)


def test_cli_can_translate_one_cached_finance_rule():
    instruction = next(k for k in json.loads(CACHE.read_text("utf-8")) if "5 minutes" in k)
    out = subprocess.check_output(
        [sys.executable, "-m", "src", "translate", instruction], text=True, timeout=10
    )
    assert "REVIEW" in out and "Compiled refund policy" not in out


def test_cli_rebuilds_the_finance_policy_offline():
    instructions = list(json.loads(CACHE.read_text("utf-8")))
    out = subprocess.run(
        [sys.executable, "-m", "src", "translate", *instructions],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout
    assert out.rstrip().endswith("same as refunds.txt")
    assert "REQUESTER · " in out and "UNSUPPORTED · " in out


def test_every_compiled_rule_has_a_pattern_and_a_read_back():
    """A new rule in a compiler fails here until the translator can explain it."""
    from src.policy import _RISKS, _TICKET_RULES
    from src.requester import _RULES as _WHO
    from src.translate import read_back

    assert set(PATTERNS) == {*_RISKS, *_TICKET_RULES, *_WHO, "ENTITLEMENT"}
    sample = {"value": 100, "percent": 1, "args": [{"op": "lt", "value": 1}, {"ttl_seconds": 1}]}
    assert all(read_back(rule, sample) for rule in PATTERNS)


def test_free_text_policy_pays_exactly_like_the_controlled_one():
    """The translator is only a layer: same artifact, same receipts, same payments."""
    from src.demo import CASES, SOURCE, demo
    from src.policy import compile_policy

    results = [translate(text) for text in json.loads(CACHE.read_text("utf-8"))]
    finance = {
        r["rule"]: r["clause"] for r in results if r.get("rule") in ("CAP", "REVIEW", "ROUTE")
    }
    translated = compile_policy("\n".join(finance[r] for r in ("CAP", "REVIEW", "ROUTE")) + "\n")
    assert translated == compile_policy(SOURCE.read_text("utf-8"))
    for case in CASES:
        assert (
            demo(translated, case)["payments"]
            == demo(compile_policy(SOURCE.read_text("utf-8")), case)["payments"]
        )
