"""The workbench checks English on fresh, replayable ledgers without saving drafts."""

import http.client
import json
import sqlite3

import pytest

from src.demo import audit
from src.policy import compile_policy
from src.server import exercise
from src.verify import verify

TEXT = (
    "Total refunds for each order must stay below $170.01. "
    "When that total is at least $74.01, require one-time human approval for this exact refund "
    "less than one second before payment. "
    "Return funds only to the original payment method."
)


def test_preview_replays_and_matches_the_cli_without_writing(monkeypatch, tmp_path):
    artifact = compile_policy(TEXT)
    cli_report = verify(artifact)
    connect = sqlite3.connect

    def memory_only(path, *args, **kwargs):
        assert path == ":memory:"
        return connect(path, *args, **kwargs)

    def offline(*args, **kwargs):
        pytest.fail("Verification must not call a model")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sqlite3, "connect", memory_only)
    monkeypatch.setattr(http.client, "HTTPConnection", offline)
    report = exercise("/api/verify", {"source": TEXT})
    assert not list(tmp_path.iterdir())
    assert report.pop("limits") == {
        "cap_cents": 17000,
        "review_from_cents": 7401,
        "expires_at_second": 1,
    }
    ledgers = report.pop("ledgers")
    assert report == cli_report
    assert len(report["checks"]) == 8
    for key, name, amounts in (
        ("route", "route", [1]),
        ("fresh", "split + 0s", [7400, 1]),
        ("expired", "split + 1s", [7400]),
        ("cap", "approved cap + 0c", [17000]),
        ("over_cap", "approved cap + 1c", [1]),
    ):
        ledger = ledgers.pop(key)
        head = report["replayed"][name]["head"]
        assert audit(ledger, head) == head
        assert ledger["artifact"] == artifact
        assert [payment["amount_cents"] for payment in ledger["payments"]] == amounts
    assert not ledgers


def test_maximum_cap_keeps_the_booking_limit_visible_and_the_export_identical(tmp_path):
    source = TEXT.replace("stay below $170.01", "not exceed $999999.99")
    preview = exercise("/api/verify", {"source": source})
    assert preview["limits"]["cap_cents"] == 99_999_999
    assert preview["unreachable_in_ledger"]
    bundle = preview["ledgers"]["over_cap"]
    assert bundle["events"][-1]["failed"] == ["CAP", "BALANCE"]
    assert audit(bundle) == bundle["head"]
    folder = tmp_path / "cli"
    verify(compile_policy(source), out=folder)
    assert bundle == json.loads((folder / "over-cap.json").read_bytes())


@pytest.mark.parametrize("field", ["out", "db", "port", "model", "artifact", "include_ledgers"])
def test_operator_and_model_parameters_are_not_http_inputs(field):
    with pytest.raises(ValueError, match="Unexpected exercise fields"):
        exercise("/api/verify", {"source": TEXT, field: 1})


@pytest.mark.parametrize(
    "source",
    [None, {"draft": TEXT}, TEXT.replace("$74.01", "about $74"), TEXT.replace("$74.01", "$200")],
)
def test_invalid_policy_never_opens_a_ledger(monkeypatch, source):
    def unexpected(*args, **kwargs):
        pytest.fail("The direct compiler must reject this before opening SQLite")

    monkeypatch.setattr(sqlite3, "connect", unexpected)
    with pytest.raises(ValueError):
        exercise("/api/verify", {"source": source})
