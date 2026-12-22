"""The workbench can preview a rewrite without contacting a model or opening a ledger."""

import http.client
import sqlite3

import pytest

from src.demo import SOURCE
from src.proposal import ClauseProblem, suggest, verify_proposal
from src.server import ROUTES, exercise

TEXT = SOURCE.read_text(encoding="ascii")


def test_boundary_questions_are_not_an_approved_interpretation():
    text = TEXT.replace("$100.00", "around twenty dollars and a cent").replace(
        "5 minutes", "a minute and a half"
    )
    with pytest.raises(ClauseProblem) as error:
        exercise("/api/suggest", {"source": text})
    item = error.value.diagnostics[1]
    assert item["status"] == "unresolved"
    assert not {"cents", "seconds", "operator", "rule", "draft"} & item.keys()
    amount, age = item["questions"]
    assert "exactly $20.01" in amount and "exactly 90 seconds old" in age


@pytest.mark.parametrize(
    "text",
    [
        TEXT.replace("$100.00", "$82 or $99"),
        TEXT.replace("5 minutes", "4 minutes or 90 seconds"),
        TEXT.replace("$100.00", "about $100").replace("$500.00", "about $500"),
        TEXT.replace("$500.00", "about $1,200"),
    ],
)
def test_questions_never_guess_between_multiple_boundaries(text):
    with pytest.raises(ClauseProblem) as error:
        suggest(text)
    assert all("questions" not in item for item in error.value.diagnostics)


def test_suggestion_is_offline_and_returns_only_a_proposal(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A wording preview must not contact a model or open SQLite")

    monkeypatch.setattr(http.client, "HTTPConnection", unexpected)
    monkeypatch.setattr(sqlite3, "connect", unexpected)
    source = TEXT.replace(
        TEXT.splitlines()[0],
        "Our upper limit on the combined refunds for a single order is USD 345.67.",
    ).replace("5 minutes", "ninety seconds")
    result = exercise("/api/suggest", {"source": source})
    assert result == suggest(source)
    assert result["status"] == "requires_operator_review"
    assert result["check"] == {
        "max_total_cents": 34567,
        "review_from_cents": 10001,
        "expires_at_second": 90,
    }
    assert "/api/accept" not in ROUTES


@pytest.mark.parametrize("extra", [{"port": 12345}, {"out": "policy.txt"}, {"db": "live.db"}])
def test_web_suggestion_takes_only_source(extra):
    with pytest.raises(ValueError, match="Unexpected exercise fields"):
        exercise("/api/suggest", {"source": TEXT, **extra})
    with pytest.raises(ValueError, match="Unexpected exercise fields"):
        exercise("/api/clarify", {"source": TEXT, "answers": {}, **extra})


def test_record_author_replies_in_browser_without_ledger_or_model(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Clarification must remain offline and independent of execution")

    monkeypatch.setattr(http.client, "HTTPConnection", unexpected)
    monkeypatch.setattr(sqlite3, "connect", unexpected)
    raw = "All told, keep each order's refunds shy of $185.05."
    source = f"{raw}\r\n{TEXT.splitlines()[1]}\r\nPut it back where it came from."
    answer = "Total refunds per order must be less than $185.05."
    route = TEXT.splitlines()[2]
    data = {"source": source, "answers": {"1": answer, "3": route}}
    proposal = exercise("/api/clarify", data)
    assert verify_proposal(proposal, proposal["digest"]) == proposal
    assert proposal["clarification"]["source"] == source
    assert proposal["draft"] == f"{answer}\r\n{TEXT.splitlines()[1]}\r\n{route}"
    assert proposal["check"]["max_total_cents"] == 18504
    assert proposal["status"] == "requires_operator_review"
    for invalid in (None, {}, {"1": answer}, {"1": answer, "3": route, "2": ""}):
        with pytest.raises(ValueError):
            exercise("/api/clarify", data | {"answers": invalid})
    with pytest.raises(ValueError, match="dollar amount"):
        exercise("/api/clarify", data | {"answers": {"1": answer.replace("05", "04"), "3": route}})
    with pytest.raises(ValueError):
        exercise("/api/clarify", data | {"source": TEXT})


@pytest.mark.parametrize("source", [None, " " * 8193, TEXT.replace("$100", "about $100")])
def test_unsuitable_text_has_no_replacement(source):
    with pytest.raises(ValueError):
        exercise("/api/suggest", {"source": source})


@pytest.mark.parametrize("separator", [" ", "\r\n", ";\t"])
def test_decline_locates_exact_words_without_echoing_source(separator):
    cap, review, route = TEXT.splitlines()
    ambiguous = review.replace("$100", "around $100").replace(", ", ",\r\n  ")
    source = separator.join([route, ambiguous, cap])
    with pytest.raises(ClauseProblem, match=r"Sentence 2 .*exact amount") as caught:
        exercise("/api/suggest", {"source": source})
    span = caught.value.span
    assert source[span["start"] : span["end"]] == ambiguous
    assert "$100" not in str(caught.value)


def test_duplicate_sentence_highlights_the_second_occurrence():
    cap, review, _ = TEXT.splitlines()
    with pytest.raises(ClauseProblem, match="Sentence 3") as caught:
        suggest(f"{cap} {review} {cap}")
    assert caught.value.span["start"] == len(f"{cap} {review} ")
    first, middle, last = caught.value.diagnostics
    assert first["status"] == last["status"] == "unresolved"
    assert "cents" not in first and "cents" not in last
    assert middle["rule"] == "review"


def test_two_unresolved_sentences_do_not_hide_a_later_role_warning(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("An incomplete reading must never go to the model or the gateway")

    monkeypatch.setattr(http.client, "HTTPConnection", unexpected)
    monkeypatch.setattr(sqlite3, "connect", unexpected)
    cap, review, _ = TEXT.splitlines()
    source = "\r\n".join(
        [
            cap.replace("$500", "around $500"),
            "Pay with a voucher.",
            review.replace("human", "manager").replace("exceed", "be at least"),
        ]
    )
    with pytest.raises(ClauseProblem, match="Sentence 1") as caught:
        suggest(source, 8181)
    a, b, c = caught.value.diagnostics
    for i, item in enumerate((a, b, c), 1):
        assert item["sentence"] == item["line"] == i
        assert source[item["span"]["start"] : item["span"]["end"]] == source.splitlines()[i - 1]
    assert a["status"] == b["status"] == "unresolved"
    assert "exact amount" in a["reason"] and "scope" in b["reason"]
    assert c["status"] == "inferred" and c["rule"] == "review"
    assert (c["operator"], c["cents"], c["seconds"]) == ("at_least", 10000, 300)
    assert "manager" in c["warning"]


def test_partial_understanding_does_not_invent_a_reference():
    review = "If that total exceeds $7, require human approval for this refund for one use less than 83 seconds ago."
    bad_route = "Pay in cash."
    for cap, status in [
        ("Total refunds per order must be less than $190.", "exact"),
        ("The cumulative refunds on each order have an upper limit of USD 190.", "exact"),
        ("Our upper limit on the combined refunds for a single order is USD 190.", "inferred"),
        ("The upper limit is unclear.", "unresolved"),
    ]:
        with pytest.raises(ClauseProblem) as caught:
            suggest(f"{cap} {review} {bad_route}")
        a, b, c = caught.value.diagnostics
        assert a["status"] == b["status"] == status
        assert c["status"] == "unresolved"
        if status == "unresolved":
            assert "rule" not in b
        else:
            assert b["operator"] == "above" and b["seconds"] == 83
