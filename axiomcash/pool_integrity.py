"""Signed pool statements, audited payout commitments, and dispute evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .core.crypto import hash_256
from .core.models import canonical_json
from .pool_accounting import Payout


DOMAIN_POOL_STATEMENT = b"axiomcash:pool:statement:v1"
DOMAIN_PAYOUT_COMMITMENT = b"axiomcash:pool:payout:v1"


class PoolSigner:
    def __init__(self, private_key: Ed25519PrivateKey | None = None) -> None:
        self.private_key = private_key or Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    def sign(self, message: bytes) -> bytes:
        return self.private_key.sign(message)

    def verify(self, message: bytes, signature: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(self.public_key).verify(signature, message)
            return True
        except Exception:
            return False


@dataclass(frozen=True)
class SignedStatement:
    height: int
    reward: int
    total_shares: int
    payout_root: bytes
    signature: bytes

    def message(self) -> bytes:
        return hash_256(
            DOMAIN_POOL_STATEMENT,
            self.height,
            self.reward,
            self.total_shares,
            self.payout_root,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "height": self.height,
            "reward": self.reward,
            "total_shares": self.total_shares,
            "payout_root": self.payout_root.hex(),
            "signature": self.signature.hex(),
        }


def _leaf(payout: Payout) -> bytes:
    return hash_256(DOMAIN_PAYOUT_COMMITMENT, payout.worker, payout.amount)


def payout_root(payouts: list[Payout]) -> bytes:
    if not payouts:
        return b"\x00" * 32
    level = [_leaf(item) for item in payouts]
    while len(level) > 1:
        next_level: list[bytes] = []
        for index in range(0, len(level), 2):
            left = level[index]
            right = level[index + 1] if index + 1 < len(level) else left
            next_level.append(hashlib.sha256(left + right).digest())
        level = next_level
    return level[0]


@dataclass(frozen=True)
class PayoutProof:
    worker: str
    amount: int
    index: int
    siblings: tuple[bytes, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "worker": self.worker,
            "amount": self.amount,
            "index": self.index,
            "siblings": [item.hex() for item in self.siblings],
        }

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "PayoutProof":
        return cls(
            worker=str(data["worker"]),
            amount=int(str(data["amount"])),
            index=int(str(data["index"])),
            siblings=tuple(bytes.fromhex(str(item)) for item in data["siblings"]),  # type: ignore[union-attr]
        )


def build_payout_proofs(payouts: list[Payout]) -> list[PayoutProof]:
    leaves = [_leaf(item) for item in payouts]
    level_sizes: list[int] = []
    current = len(leaves)
    while current > 1:
        level_sizes.append(current)
        current = (current + 1) // 2
    proofs: list[PayoutProof] = []
    levels: list[list[bytes]] = [leaves]
    while len(levels[-1]) > 1:
        current = levels[-1]
        next_level: list[bytes] = []
        for pair in range(0, len(current), 2):
            left = current[pair]
            right = current[pair + 1] if pair + 1 < len(current) else left
            next_level.append(hashlib.sha256(left + right).digest())
        levels.append(next_level)
    for index, payout in enumerate(payouts):
        siblings: list[bytes] = []
        position = index
        for level in levels[:-1]:
            sibling = position ^ 1
            siblings.append(level[sibling] if sibling < len(level) else level[position])
            position //= 2
        proofs.append(PayoutProof(payout.worker, payout.amount, index, tuple(siblings)))
    return proofs


def verify_payout_proof(root: bytes, proof: PayoutProof) -> bool:
    digest = _leaf(Payout(proof.worker, proof.amount))
    position = proof.index
    for sibling in proof.siblings:
        if sibling == b"":
            position //= 2
            continue
        if position & 1:
            digest = hashlib.sha256(sibling + digest).digest()
        else:
            digest = hashlib.sha256(digest + sibling).digest()
        position //= 2
    return hmac.compare_digest(digest, root)


@dataclass(frozen=True)
class DisputeEvidence:
    statement: SignedStatement
    payout_proof: PayoutProof
    claimed_amount: int
    reason: str

    def message(self) -> bytes:
        return hash_256(
            DOMAIN_POOL_STATEMENT,
            self.statement.height,
            self.claimed_amount,
            self.reason,
        )

    def verify(self, signer: PoolSigner, root: bytes) -> bool:
        return (
            signer.verify(self.statement.message(), self.statement.signature)
            and verify_payout_proof(root, self.payout_proof)
            and self.payout_proof.amount != self.claimed_amount
        )
