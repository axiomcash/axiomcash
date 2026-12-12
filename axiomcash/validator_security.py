"""Validator double-vote detection, weak-subjectivity checkpoints, and long-range defense."""

from __future__ import annotations

from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .consensus import Validator
from .core.crypto import hash_256
from .pool_integrity import PoolSigner


DOMAIN_DOUBLE_VOTE = b"axiomcash:validator:double-vote:v1"
DOMAIN_WEAK_CHECKPOINT = b"axiomcash:validator:weak-checkpoint:v1"


@dataclass(frozen=True)
class EquivocationProof:
    validator: str
    height: int
    left_hash: str
    right_hash: str
    left_signature: bytes
    right_signature: bytes

    def left_message(self) -> bytes:
        return hash_256(DOMAIN_DOUBLE_VOTE, self.validator, self.height, self.left_hash)

    def right_message(self) -> bytes:
        return hash_256(DOMAIN_DOUBLE_VOTE, self.validator, self.height, self.right_hash)

    def to_json(self) -> dict[str, object]:
        return {
            "validator": self.validator,
            "height": self.height,
            "left_hash": self.left_hash,
            "right_hash": self.right_hash,
            "left_signature": self.left_signature.hex(),
            "right_signature": self.right_signature.hex(),
        }


class DoubleVoteDetector:
    def __init__(self) -> None:
        self.votes: dict[tuple[str, int], dict[str, bytes]] = {}
        self.proofs: list[EquivocationProof] = []

    def record(self, validator: str, height: int, block_hash: str, signature: bytes) -> EquivocationProof | None:
        key = (validator, height)
        bucket = self.votes.setdefault(key, {})
        if block_hash in bucket:
            return None
        if bucket:
            other = next(iter(bucket))
            proof = EquivocationProof(
                validator,
                height,
                other,
                block_hash,
                bucket[other],
                signature,
            )
            self.proofs.append(proof)
            return proof
        bucket[block_hash] = signature
        return None


@dataclass(frozen=True)
class WeakSubjectivityCheckpoint:
    height: int
    block_hash: str
    epoch: int
    signature: bytes

    def message(self) -> bytes:
        return hash_256(DOMAIN_WEAK_CHECKPOINT, self.height, self.block_hash, self.epoch)

    def to_json(self) -> dict[str, object]:
        return {
            "height": self.height,
            "block_hash": self.block_hash,
            "epoch": self.epoch,
            "signature": self.signature.hex(),
        }


class WeakSubjectivityGuard:
    def __init__(self, signer: PoolSigner, max_age_epochs: int = 2) -> None:
        self.signer = signer
        self.max_age_epochs = max_age_epochs
        self.checkpoint: WeakSubjectivityCheckpoint | None = None

    def publish(self, height: int, block_hash: str, epoch: int) -> WeakSubjectivityCheckpoint:
        checkpoint = WeakSubjectivityCheckpoint(height, block_hash, epoch, b"")
        signature = self.signer.sign(checkpoint.message())
        signed = WeakSubjectivityCheckpoint(height, block_hash, epoch, signature)
        self.checkpoint = signed
        return signed

    def verify(self, checkpoint: WeakSubjectivityCheckpoint) -> bool:
        return self.signer.verify(checkpoint.message(), checkpoint.signature)

    def rejects_chain(self, current_epoch: int, tip_height: int, tip_hash: str) -> bool:
        checkpoint = self.checkpoint
        if checkpoint is None or not self.verify(checkpoint):
            return False
        if current_epoch - checkpoint.epoch > self.max_age_epochs:
            return True
        return tip_height < checkpoint.height or (
            tip_height == checkpoint.height and tip_hash != checkpoint.block_hash
        )
