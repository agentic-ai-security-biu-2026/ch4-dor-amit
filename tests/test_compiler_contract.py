"""Verify English policy boundaries against actual synthetic payments and replayed receipts."""

from contextlib import closing

import pytest

from src.demo import SOURCE, request
from src.gateway import Gateway, replay_export
from src.io_utils import decode, digest
from src.policy import compile_policy, compile_ticket_policy, load_artifact, load_ticket_artifact

FINANCE = SOURCE.read_text(encoding="ascii")
TICKETS = SOURCE.with_name("tickets.txt").read_text(encoding="ascii")


@pytest.mark.parametrize(
    ("compiler", "loader", "text", "section", "alternative"),
    [
        (compile_policy, load_artifact, FINANCE, "controls", FINANCE.replace("100.00", "101.00")),
        (
            compile_ticket_policy,
            load_ticket_artifact,
            TICKETS,
            "rules",
            TICKETS.replace("invalidates", "voids"),
        ),
    ],
    ids=["refund", "ticket"],
)
def test_source_boundary_and_recompilation(compiler, loader, text, section, alternative):
    quotes = [line.removesuffix(".").replace(",", " \t,") + " \t. " for line in text.splitlines()]
    source = ("\r\n" + "\r".join(quotes)).ljust(8192, "\t")
    artifact = loader(compiler(source))
    assert artifact["source"] == source
    assert [(r["line"], r["quote"]) for r in artifact[section]] == list(
        enumerate(source.splitlines()[1:], 2)
    )
    for bad in [source + " ", text.strip() + " .", text + "\x7f", text + "\u2028"]:
        with pytest.raises(ValueError):
            compiler(bad)
    # A new digest does not make an edited rule consistent with the quoted source.
    artifact[section] = compiler(alternative)[section]
    del artifact["digest"]
    artifact["digest"] = digest(artifact)
    with pytest.raises(ValueError, match="does not match"):
        loader(artifact)


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e309", "-9.9e500"])
def test_nonfinite_json_is_rejected_before_validation(number):
    with pytest.raises(ValueError, match="JSON number"):
        decode('{"value":' + number + "}")


@pytest.mark.parametrize("duration", ["24 hours", "1440 minutes", "86400 seconds"])
def test_largest_money_and_time_boundaries_reach_the_ledger(duration):
    source = (
        FINANCE.replace("$500.00", "$999999.99")
        .replace("exceed $100.00,", "be at least $999999.99 \t,")
        .replace("5 minutes", duration)
    )
    for invalid in ["86401 seconds", "1441 minutes", "1.0 hour", "01 hour"]:
        with pytest.raises(ValueError):
            compile_policy(source.replace(duration, invalid))
    now = 0
    with closing(
        Gateway(compile_policy(source), clock=lambda: now, orders={"N-720": [99_999_999, "card-A"]})
    ) as ledger:
        assert ledger.call("a", request("under", 99_999_998))["decision"] == "allow"
        last = request("last", 1)
        hold = ledger.call("b", last)
        assert hold["failed"] == ["REVIEW"]
        assert ledger.approve(hold["hash"])["decision"] == "approve"
        now = 86_400
        expired = ledger.call("b", last)
        assert expired["failed"] == ["REVIEW"]
        assert ledger.approve(expired["hash"])["decision"] == "approve"
        now += 86_399
        assert ledger.call("b", last)["decision"] == "allow"
        assert ledger.db.execute("SELECT sum(cents) FROM refunds").fetchone() == (99_999_999,)
        replay_export(ledger.export())


def test_ticket_rule_voids_only_before_departure():
    now = 9
    with closing(
        Gateway(
            compile_policy(FINANCE),
            clock=lambda: now,
            tickets=compile_ticket_policy(TICKETS),
            orders={"N-720": [100, "card-A"]},
            trains={"N-720": "T-1"},
            departures={"T-1": [10, 20]},
        )
    ) as g:
        assert g.call("a", request("before", 1))["decision"] == "allow"
        assert g.scan("N-720")["failed"] == ["VOID"]
        now = 10
        assert g.call("a", request("at", 1))["decision"] == "allow"
        assert {key for (key,) in g.db.execute("SELECT request_id FROM refunds")} == {
            "before",
            "at",
        }
        replay_export(g.export())
