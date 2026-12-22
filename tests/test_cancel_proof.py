"""Detached operator proofs, independent of gateway state and replay."""

import pytest

from src.io_utils import digest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.protection import sign, verify_signature


def receipt(**fields):
    return dict(fields, hash=digest(fields))


HOLD = receipt(action="refund", decision="deny", failed=["REVIEW"], amount_cents=5500)
REF = HOLD["hash"]


@pytest.fixture
def operator(tmp_path, monkeypatch):
    monkeypatch.setattr("src.protection.time", lambda: 1000)
    private = Ed25519PrivateKey.generate()
    key = tmp_path / "operator.key"
    key.write_bytes(private.private_bytes_raw())
    key.chmod(0o600)
    reviewer = private.public_key().public_bytes_raw().hex()
    return key, {"reviewer": reviewer, "starts": 1000, "expires": 1500}


def test_exact_wire_bytes_and_independent_actions(operator):
    key, scope = operator
    private = Ed25519PrivateKey.from_private_bytes(key.read_bytes())
    approval = sign(HOLD, REF, key)
    cancellation = sign(HOLD, REF, key, cancel=True)
    for action, proof in [("approve", approval), ("cancel", cancellation)]:
        message = f'["switchyard.{action}/v1","{REF}",1000]'.encode()
        assert proof == {"issued": 1000, "signature": private.sign(message).hex()}
    assert verify_signature(scope, REF, approval, 1000, 300) == 1000
    with pytest.raises(ValueError, match="signature"):
        verify_signature(scope, REF, approval, 1000, 300, cancel=True)
    with pytest.raises(ValueError, match="signature"):
        verify_signature(scope, REF, cancellation, 1000, 300)


def test_cancellation_binds_the_approval_itself(operator):
    key, scope = operator
    approval = sign(HOLD, REF, key)
    fields = {
        "action": "approve",
        "decision": "approve",
        "failed": [],
        "ref": REF,
        "proof": approval,
    }
    grant = receipt(**fields)
    ref = grant["hash"]
    proof = sign(grant, ref, key, cancel=True)
    assert verify_signature(scope, ref, proof, 1000, 300, cancel=True) == 1000
    with pytest.raises(ValueError, match="signature"):
        verify_signature(scope, REF, proof, 1000, 300, cancel=True)
    with pytest.raises(ValueError):
        sign(grant, ref, key)
    for change in ({"proof": None}, {"proof": {}}, {"ref": ""}, {"failed": ["PENDING"]}):
        invalid = receipt(**(fields | change))
        with pytest.raises(ValueError):
            sign(invalid, invalid["hash"], key, cancel=True)


def test_cancellation_requires_exact_review_receipt(operator):
    key, _ = operator
    for invalid in (
        receipt(action="refund", decision="deny", failed=["REVIEW", "CAP"]),
        receipt(action="refund", decision="deny", failed=["REVIEW_OPEN"]),
        receipt(action="refund", decision="allow", failed=[]),
        HOLD | {"amount_cents": 5501},
    ):
        with pytest.raises(ValueError):
            sign(invalid, invalid["hash"], key, cancel=True)
    with pytest.raises(ValueError):
        sign(HOLD, "0" * 64, key, cancel=True)


def test_cancellation_freshness_scope_and_proof_shape(operator):
    key, scope = operator
    proof = sign(HOLD, REF, key, cancel=True)
    assert verify_signature(scope, REF, proof, 1299, 300, cancel=True) == 1000
    for profile, now in (
        (scope, 1300),
        (scope | {"starts": 999}, 999),
        (scope | {"starts": 1001}, 1001),
        (scope | {"expires": 1100}, 1100),
    ):
        with pytest.raises(ValueError, match="cancellation"):
            verify_signature(profile, REF, proof, now, 300, cancel=True)
    for change in ({"issued": True}, {"signature": "00"}, {"extra": 1}, {"issued": 1001}):
        with pytest.raises(ValueError):
            verify_signature(scope, REF, proof | change, 1001, 300, cancel=True)
