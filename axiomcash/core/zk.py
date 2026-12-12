"""Transparent Schnorr proof-of-knowledge primitives for shielded spends.

This is a real Sigma protocol made non-interactive with Fiat-Shamir. It proves
knowledge of a spending secret that controls a commitment without revealing the
secret. It is a prototype primitive: it is not a STARK/SNARK and does not hide
the transaction amount, which remains explicit for balance conservation.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
G = (GX, GY)
PROOF_PREFIX = b"axiomcash:zk:schnorr:v2"
DOMAIN_NULLIFIER = b"axiomcash:zk:nullifier:v1"
DOMAIN_CHALLENGE = b"axiomcash:zk:challenge:v1"


Point = tuple[int, int] | None


def _mod(value: int) -> int:
    return value % P


def _mod_n(value: int) -> int:
    return value % N


def _add(a: Point, b: Point) -> Point:
    if a is None:
        return b
    if b is None:
        return a
    x1, y1 = a
    x2, y2 = b
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if a == b:
        lam = _mod(3 * x1 * x1 * pow(2 * y1, P - 2, P))
    else:
        lam = _mod((y2 - y1) * pow(x2 - x1, P - 2, P))
    x3 = _mod(lam * lam - x1 - x2)
    y3 = _mod(lam * (x1 - x3) - y1)
    return (x3, y3)


def _mul(scalar: int, point: Point) -> Point:
    if point is None or scalar % N == 0:
        return None
    result: Point = None
    addend = point
    value = scalar % N
    while value:
        if value & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        value >>= 1
    return result


def _neg(point: Point) -> Point:
    if point is None:
        return None
    x, y = point
    return (x, _mod(-y))


def compress(point: Point) -> bytes:
    if point is None:
        raise ValueError("cannot compress point at infinity")
    x, y = point
    return bytes([0x02 | (y & 1)]) + x.to_bytes(32, "big")


def decompress(data: bytes) -> Point:
    if len(data) != 33 or data[0] not in (0x02, 0x03):
        raise ValueError("invalid compressed point")
    x = int.from_bytes(data[1:], "big")
    if x >= P:
        raise ValueError("invalid point coordinate")
    alpha = _mod(x * x * x + 7)
    y = pow(alpha, (P + 1) // 4, P)
    if _mod(y * y) != alpha:
        raise ValueError("point is not on curve")
    if (y & 1) != (data[0] & 1):
        y = _mod(-y)
    return (x, y)


def verify_amount_commitment(commitment: bytes, value: int, randomness: int) -> bool:
    from ..stark import amount_commit

    try:
        return amount_commit(value, randomness) == commitment
    except ValueError:
        return False


def scalar_from_bytes(data: bytes) -> int:
    return int.from_bytes(hashlib.sha256(data).digest(), "big") % N or 1


def commitment_for_secret(secret: int) -> bytes:
    return compress(_mul(secret, G))


def nullifier_for_secret(secret: int) -> bytes:
    return hashlib.sha256(DOMAIN_NULLIFIER + secret.to_bytes(32, "big")).digest()


def _challenge(public_point: bytes, nonce_point: bytes, context: bytes) -> int:
    digest = hashlib.sha256(
        DOMAIN_CHALLENGE + public_point + nonce_point + context
    ).digest()
    return int.from_bytes(digest, "big") % N or 1


def create_spend_proof(
    secret: int,
    context: bytes,
    nonce: int | None = None,
) -> tuple[bytes, bytes, bytes]:
    public_point = commitment_for_secret(secret)
    nonce = secrets.randbelow(N - 1) + 1 if nonce is None else nonce % N or 1
    nonce_point = compress(_mul(nonce, G))
    challenge = _challenge(public_point, nonce_point, context)
    response = _mod_n(nonce + challenge * secret)
    proof = (
        PROOF_PREFIX
        + nonce_point
        + response.to_bytes(32, "big")
        + challenge.to_bytes(32, "big")
    )
    return public_point, nullifier_for_secret(secret), proof


def verify_spend_proof(
    commitment: bytes,
    nullifier: bytes,
    proof: bytes,
    context: bytes,
) -> bool:
    if not proof.startswith(PROOF_PREFIX):
        return False
    if len(proof) != len(PROOF_PREFIX) + 33 + 32 + 32:
        return False
    if len(nullifier) != 32:
        return False
    try:
        public_point = decompress(commitment)
    except ValueError:
        return False
    nonce_point = proof[len(PROOF_PREFIX) : len(PROOF_PREFIX) + 33]
    response = int.from_bytes(
        proof[len(PROOF_PREFIX) + 33 : len(PROOF_PREFIX) + 65], "big"
    )
    challenge = int.from_bytes(
        proof[len(PROOF_PREFIX) + 65 : len(PROOF_PREFIX) + 97], "big"
    )
    if response <= 0 or response >= P or challenge <= 0 or challenge >= N:
        return False
    try:
        nonce_candidate = decompress(nonce_point)
    except ValueError:
        return False
    expected = _add(_mul(response, G), _mul(challenge, _neg(public_point)))
    if expected is None or compress(expected) != nonce_point:
        return False
    expected_challenge = _challenge(commitment, nonce_point, context)
    return hmac.compare_digest(
        challenge.to_bytes(32, "big"), expected_challenge.to_bytes(32, "big")
    )
