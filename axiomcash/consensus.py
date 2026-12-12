"""Prototype BFT finality gadget with vote aggregation and certificates."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .core.crypto import hash_256
from .core.models import canonical_json


DOMAIN_FINALITY_VOTE = b"axiomcash:finality:vote:v1"


@dataclass(frozen=True)
class Validator:
    node_id: str
    public_key: bytes

    def to_json(self) -> dict[str, str]:
        return {"node_id": self.node_id, "public_key": self.public_key.hex()}


@dataclass(frozen=True)
class Vote:
    validator: str
    height: int
    block_hash: str
    signature: bytes

    def message(self) -> bytes:
        return hash_256(
            DOMAIN_FINALITY_VOTE,
            self.validator,
            self.height,
            self.block_hash,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "validator": self.validator,
            "height": self.height,
            "block_hash": self.block_hash,
            "signature": self.signature.hex(),
        }

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "Vote":
        return cls(
            validator=str(data["validator"]),
            height=int(str(data["height"])),
            block_hash=str(data["block_hash"]),
            signature=bytes.fromhex(str(data["signature"])),
        )


@dataclass(frozen=True)
class FinalityCertificate:
    height: int
    block_hash: str
    votes: tuple[Vote, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "height": self.height,
            "block_hash": self.block_hash,
            "votes": [vote.to_json() for vote in self.votes],
        }

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "FinalityCertificate":
        return cls(
            height=int(str(data["height"])),
            block_hash=str(data["block_hash"]),
            votes=tuple(Vote.from_json(vote) for vote in data["votes"]),
        )

    @property
    def digest(self) -> str:
        return hash_256(canonical_json(self.to_json())).hex()


class ValidatorKey:
    def __init__(self, node_id: str, private_key: Ed25519PrivateKey | None = None) -> None:
        self.node_id = node_id
        self.private_key = private_key or Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    def validator(self) -> Validator:
        return Validator(self.node_id, self.public_key)

    def vote(self, height: int, block_hash: str) -> Vote:
        vote = Vote(self.node_id, height, block_hash, b"")
        signature = self.private_key.sign(vote.message())
        return Vote(self.node_id, height, block_hash, signature)

    @classmethod
    def from_bytes(cls, node_id: str, raw: bytes) -> "ValidatorKey":
        return cls(
            node_id,
            Ed25519PrivateKey.from_private_bytes(raw),
        )

    def private_bytes(self) -> bytes:
        return self.private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )


class FinalityGadget:
    def __init__(self, validators: list[Validator], threshold: float = 2 / 3) -> None:
        if not validators:
            raise ValueError("validator set cannot be empty")
        self.validators = {validator.node_id: validator for validator in validators}
        self.threshold = threshold
        self.certificates: dict[int, FinalityCertificate] = {}
        self.votes: dict[int, dict[str, Vote]] = {}

    @property
    def quorum(self) -> int:
        return int(len(self.validators) * self.threshold) + 1

    def verify_vote(self, vote: Vote) -> bool:
        validator = self.validators.get(vote.validator)
        if validator is None:
            return False
        try:
            Ed25519PublicKey.from_public_bytes(validator.public_key).verify(
                vote.signature, vote.message()
            )
            return True
        except Exception:
            return False

    def add_vote(self, vote: Vote) -> bool:
        if not self.verify_vote(vote):
            return False
        bucket = self.votes.setdefault(vote.height, {})
        existing = bucket.get(vote.validator)
        if existing is not None and existing.block_hash != vote.block_hash:
            return False
        bucket[vote.validator] = vote
        return True

    def build_certificate(self, height: int, block_hash: str) -> FinalityCertificate | None:
        matching = [
            vote
            for vote in self.votes.get(height, {}).values()
            if vote.block_hash == block_hash
        ]
        if len(matching) < self.quorum:
            return None
        certificate = FinalityCertificate(height, block_hash, tuple(sorted(matching, key=lambda item: item.validator)))
        self.certificates[height] = certificate
        return certificate

    def finalized_height(self) -> int:
        return max(self.certificates, default=-1)

    def verify_certificate(self, certificate: FinalityCertificate) -> bool:
        seen: set[str] = set()
        for vote in certificate.votes:
            if vote.height != certificate.height:
                return False
            if vote.block_hash != certificate.block_hash:
                return False
            if vote.validator in seen or not self.verify_vote(vote):
                return False
            seen.add(vote.validator)
        return len(seen) >= self.quorum
