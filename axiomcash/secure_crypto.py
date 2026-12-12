"""Cryptographic operational hygiene helpers.

Python cannot guarantee constant-time execution for arbitrary code. These
helpers reduce accidental secret leakage by centralizing comparisons, hashing,
and best-effort key wiping, and by avoiding direct secret branching in callers.
"""

from __future__ import annotations

import hashlib
import hmac

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


DOMAIN_KEY_COMMITMENT = b"axiomcash:key-commitment:v1"


def secure_compare(left: bytes, right: bytes) -> bool:
    return hmac.compare_digest(left, right)


def key_commitment(public_key: bytes) -> bytes:
    return hashlib.sha256(DOMAIN_KEY_COMMITMENT + public_key).digest()


def generate_signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def export_private_key(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )


def import_private_key(raw: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(raw)


def wipe_secret_buffer(buffer: bytearray) -> None:
    for index in range(len(buffer)):
        buffer[index] = 0


def domain_hash(domain: bytes, payload: bytes) -> bytes:
    return hashlib.sha256(domain + payload).digest()
