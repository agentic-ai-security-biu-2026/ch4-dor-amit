"""Ledger scope and detached operator signatures for protected ledgers."""

import os
import re
import secrets
import stat
from contextlib import closing
from pathlib import Path
from time import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .io_utils import canonical, decode, digest


def _hex(value: object, length: int = 64) -> bool:
    return type(value) is str and re.fullmatch(f"[0-9a-f]{{{length}}}", value) is not None


def validate_scope(scope: dict) -> None:
    """A protected ledger names its own root, the reviewer key and a validity window."""
    if (
        type(scope) is not dict
        or scope.keys() != {"ledger", "reviewer", "starts", "expires"}
        or not _hex(scope["ledger"])
        or not _hex(scope["reviewer"])
        or type(scope["starts"]) is not int
        or type(scope["expires"]) is not int
        or not 0 <= scope["starts"] < scope["expires"]
    ):
        raise ValueError("Invalid protected ledger configuration")


def _message(receipt: str, issued: int, cancel: bool) -> bytes:
    # Receipt commits to the exact request, chain prefix, policy and unique ledger root.
    domain = "switchyard.cancel/v1" if cancel else "switchyard.approve/v1"
    return canonical([domain, receipt, issued]).encode()


def _proof_shape(proof: object) -> bool:
    return (
        type(proof) is dict
        and set(proof) == {"issued", "signature"}
        and type(proof["issued"]) is int
        and _hex(proof["signature"], 128)
    )


def _signable(held: dict, cancel: bool) -> bool:
    if held.get("action") == "refund":
        return held.get("decision") == "deny" and held.get("failed") == ["REVIEW"]
    # The gateway replays the approval and checks that the grant is still unpaid.
    return (
        cancel
        and held.get("action") == "approve"
        and held.get("decision") == "approve"
        and held.get("failed") == []
        and _hex(held.get("ref"))
        and _proof_shape(held.get("proof"))
    )


def sign(held: dict, expected: str, key: Path, *, cancel: bool = False) -> dict:
    """Sign the selected review hold or, for cancellation, its approval receipt."""
    if (
        type(held) is not dict
        or type(cancel) is not bool
        or not _signable(held, cancel)
        or not _hex(expected)
        or held.get("hash") != expected
        or digest({k: v for k, v in held.items() if k != "hash"}) != expected
    ):
        if cancel:
            raise ValueError("Expected a review hold or signed approval and its exact receipt hash")
        raise ValueError("Expected the reviewed hold and its exact receipt hash")
    with key.open("rb") as f:
        mode = os.fstat(f.fileno()).st_mode
        if not stat.S_ISREG(mode) or (os.name == "posix" and mode & 0o077):
            raise ValueError("Use an operator-only signing key file")
        private = Ed25519PrivateKey.from_private_bytes(f.read(33))
    issued = int(time())
    return {"issued": issued, "signature": private.sign(_message(expected, issued, cancel)).hex()}


def verify_signature(
    scope: dict, ref: str, proof: dict, now: int, ttl: int, *, cancel: bool = False
) -> int:
    if (
        type(cancel) is not bool
        or not _proof_shape(proof)
        or not scope["starts"] <= proof["issued"] <= now < scope["expires"]
        or now - proof["issued"] >= ttl
    ):
        if cancel:
            raise ValueError("A current signed cancellation is required")
        raise ValueError("A current signed approval is required")
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(scope["reviewer"]))
    try:
        public.verify(bytes.fromhex(proof["signature"]), _message(ref, proof["issued"], cancel))
    except InvalidSignature as exc:
        raise ValueError("Invalid operator signature") from exc
    return proof["issued"]


def initialize(directory: Path, key: Path, *, policy: str | None = None) -> dict:
    """Provision a new synthetic ledger and reviewer key. Never reuse a ledger or a private key."""
    from .demo import SOURCE
    from .gateway import Gateway
    from .policy import compile_policy

    if key.suffix != ".key" or key.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Choose a new .key file outside the ledger directory")
    finance = compile_policy(SOURCE.read_text(encoding="utf-8") if policy is None else policy)
    private = Ed25519PrivateKey.generate()
    now = int(time())
    scope = {
        "ledger": secrets.token_hex(32),
        "reviewer": private.public_key().public_bytes_raw().hex(),
        "starts": now,
        "expires": now + 3600,
    }
    validate_scope(scope)  # Validate the snapshot before writing the key or ledger.
    profile = {"artifact": finance, "protection": scope}
    directory.mkdir(mode=0o700)
    try:
        with open(key, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            output.write(private.private_bytes_raw())
    except OSError:
        directory.rmdir()  # Only the empty folder created above.
        raise
    with closing(Gateway(path=directory / "refunds.sqlite", **profile)) as g:
        head = g.export()["head"]
    (directory / "profile.json").write_text(canonical(profile), encoding="utf-8")
    return {"root": head, "expires": now + 3600, "profile_digest": digest(profile)}


def load_profile(path: Path) -> dict:
    profile = decode(path.read_bytes())
    if (
        type(profile) is not dict
        or set(profile) != {"artifact", "protection"}
        or any(value is None for value in profile.values())
    ):
        raise ValueError("Incomplete protected ledger profile")
    return profile
