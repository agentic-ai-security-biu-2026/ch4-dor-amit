import json
from pathlib import Path

import pytest

from src.policy import compile_policy

pytest.importorskip("z3")
from src import proof

SOURCE = (Path(__file__).parents[1] / "policies/refunds.txt").read_text()


@pytest.mark.parametrize(
    ("text", "cap", "review", "ttl"),
    [
        (SOURCE, 50000, 10000, 300),
        (SOURCE.replace("would exceed", "would reach at least"), 50000, 9999, 300),
        (
            SOURCE.replace(
                SOURCE.splitlines()[0], "Total refunds per order must be less than $500."
            ),
            49999,
            10000,
            300,
        ),
        (
            SOURCE.replace("500.00", "0.02")
            .replace("100.00", "0.01")
            .replace("5 minutes", "1 second"),
            2,
            1,
            1,
        ),
    ],
)
def test_minimal_witnesses(text, cap, review, ttl):
    policy = compile_policy(text)
    assert proof.prove_limits(policy, (cap, review, ttl)) is None
    result = proof.witnesses(policy)
    assert json.loads(json.dumps(result))["digest"] == policy["digest"]
    assert result["ir_vs_normalized_limits_counterexample"] == "unsat"
    for name, clause, field, x, y in [
        ("cap", "CAP", "projected_cents", cap, cap + 1),
        ("threshold", "REVIEW", "projected_cents", review, review + 1),
        ("expiry", "REVIEW", "approval_age", ttl - 1, ttl),
        ("route", "ROUTE", "original", True, False),
    ]:
        pair = result["pairs"][name]
        allow, deny = pair["allow"], pair["deny"]
        assert allow["failed"] == [] and allow[field] == x
        assert deny == {**allow, "failed": [clause], field: y}
    split = result["split"]
    a, b = (case["projected_cents"] for case in split["individually"])
    assert a + b == split["cumulative"]["projected_cents"] == review + 1
    assert 0 <= b - a <= 1
    assert split["cumulative"]["failed"] == ["REVIEW"]


@pytest.mark.parametrize("index", range(3))
@pytest.mark.parametrize("drift", [-1, 1])
def test_proof_detects_one_cent_or_second_drift(index, drift):
    expected = [50000, 10000, 300]
    expected[index] += drift
    with pytest.raises(ValueError, match="IR agreement"):
        proof.prove_limits(compile_policy(SOURCE), tuple(expected))


@pytest.mark.parametrize(
    "expected",
    [
        None,
        [50000, 10000, 300],
        (50000, 10000),
        (50000, 10000, 300, 1),
        (50000.0, 10000, 300),
        (50000, "10000", 300),
        (50000, 10000, True),
        (50000, 0, 300),
        (50000, 50000, 300),
        (100_000_000, 10000, 300),
        (50000, 10000, 0),
        (50000, 10000, 86401),
    ],
)
def test_proof_rejects_invalid_limits(expected):
    with pytest.raises(ValueError, match="expected limits"):
        proof.prove_limits(compile_policy(SOURCE), expected)


def test_proof_validates_artifact():
    policy = compile_policy(SOURCE)
    policy["digest"] = "changed"
    with pytest.raises(ValueError, match="artifact does not match"):
        proof.prove_limits(policy, (50000, 10000, 300))


def test_independent_proof_does_not_read_normalized_limits(monkeypatch):
    monkeypatch.setattr(proof, "limits", lambda _: pytest.fail("unexpected normalization"))
    proof.prove_limits(compile_policy(SOURCE), (50000, 10000, 300))


def test_proof_rejects_unknown(monkeypatch):
    monkeypatch.setattr(proof.z3.Solver, "check", lambda self: proof.z3.unknown)
    with pytest.raises(ValueError, match="IR agreement"):
        proof.prove_limits(compile_policy(SOURCE), (50000, 10000, 300))


def test_proof_detects_guard_error_even_when_cap_denies(monkeypatch):
    translate = proof._translate

    def broken_route(node, fields):
        result = translate(node, fields)
        if node["op"] == "eq":
            return proof.z3.Or(
                result, proof.z3.And(fields["projected_cents"] > 50000, fields["approval_age"] < -1)
            )
        return result

    monkeypatch.setattr(proof, "_translate", broken_route)
    with pytest.raises(ValueError, match="IR agreement"):
        proof.prove_limits(compile_policy(SOURCE), (50000, 10000, 300))


def test_solver_detects_wrong_normalization(monkeypatch):
    monkeypatch.setattr(proof, "limits", lambda _: (50000, 9999, 300))
    with pytest.raises(ValueError, match="IR agreement"):
        proof.witnesses(compile_policy(SOURCE))


def test_concrete_replay_detects_broken_evaluator(monkeypatch):
    monkeypatch.setattr(proof, "evaluate", lambda *args, **kwargs: [])
    with pytest.raises(ValueError, match="Evaluator failed"):
        proof.witnesses(compile_policy(SOURCE))


def test_published_witnesses_reproduce():
    path = Path(__file__).parents[1] / "experiments" / "data" / "witnesses.json"
    assert json.loads(path.read_bytes()) == proof.witnesses(compile_policy(SOURCE))
