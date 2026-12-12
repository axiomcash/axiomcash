"""Formal validator governance: proposals, weighted votes, slashing, and upgrades."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .consensus import Validator
from .core.crypto import hash_256
from .core.models import canonical_json


DOMAIN_GOV_VOTE = b"axiomcash:governance:vote:v1"
DOMAIN_SLASH = b"axiomcash:governance:slash:v1"


@dataclass
class ValidatorRecord:
    validator: Validator
    stake: int = 1
    active: bool = True
    metadata: dict[str, object] = field(default_factory=dict)

    def to_json(self) -> dict[str, object]:
        return {
            "validator": self.validator.to_json(),
            "stake": self.stake,
            "active": self.active,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class GovernanceVote:
    voter: str
    proposal_id: str
    approve: bool
    signature: bytes

    def message(self) -> bytes:
        return hash_256(
            DOMAIN_GOV_VOTE,
            self.voter,
            self.proposal_id,
            1 if self.approve else 0,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "voter": self.voter,
            "proposal_id": self.proposal_id,
            "approve": self.approve,
            "signature": self.signature.hex(),
        }


@dataclass
class Proposal:
    proposal_id: str
    title: str
    payload: dict[str, object]
    proposer: str
    created_at: float = field(default_factory=time.time)
    votes: dict[str, GovernanceVote] = field(default_factory=dict)

    def status(self, total_stake: int, threshold: float = 0.5) -> str:
        approvals = sum(
            stake for voter, vote in self.votes.items()
            if vote.approve and (stake := total_stake)
        )
        return "approved" if approvals > total_stake * threshold else "pending"

    def to_json(self) -> dict[str, object]:
        return {
            "proposal_id": self.proposal_id,
            "title": self.title,
            "payload": self.payload,
            "proposer": self.proposer,
            "created_at": self.created_at,
            "votes": [vote.to_json() for vote in self.votes.values()],
        }


@dataclass(frozen=True)
class SlashingEvidence:
    validator: str
    reason: str
    height: int
    block_hash: str
    signature: bytes

    def message(self) -> bytes:
        return hash_256(
            DOMAIN_SLASH,
            self.validator,
            self.reason,
            self.height,
            self.block_hash,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "validator": self.validator,
            "reason": self.reason,
            "height": self.height,
            "block_hash": self.block_hash,
            "signature": self.signature.hex(),
        }


class Governance:
    def __init__(self, threshold: float = 0.5, slash_bps: int = 1_000) -> None:
        self.records: dict[str, ValidatorRecord] = {}
        self.keys: dict[str, Ed25519PrivateKey] = {}
        self.proposals: dict[str, Proposal] = {}
        self.threshold = threshold
        self.slash_bps = slash_bps

    def register(self, node_id: str, stake: int, private_key: Ed25519PrivateKey | None = None) -> ValidatorRecord:
        key = private_key or Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        record = ValidatorRecord(Validator(node_id, public), stake=stake)
        self.records[node_id] = record
        self.keys[node_id] = key
        return record

    @property
    def total_stake(self) -> int:
        return sum(record.stake for record in self.records.values() if record.active)

    def propose(self, proposal_id: str, title: str, payload: dict[str, object], proposer: str) -> Proposal:
        if proposer not in self.records:
            raise ValueError("unknown proposer")
        proposal = Proposal(proposal_id, title, payload, proposer)
        self.proposals[proposal_id] = proposal
        return proposal

    def vote(self, proposal_id: str, voter: str, approve: bool) -> GovernanceVote:
        if voter not in self.keys or proposal_id not in self.proposals:
            raise ValueError("unknown voter or proposal")
        vote = GovernanceVote(voter, proposal_id, approve, b"")
        signature = self.keys[voter].sign(vote.message())
        signed = GovernanceVote(voter, proposal_id, approve, signature)
        self.proposals[proposal_id].votes[voter] = signed
        return signed

    def verify_vote(self, vote: GovernanceVote) -> bool:
        record = self.records.get(vote.voter)
        if record is None:
            return False
        try:
            Ed25519PublicKey.from_public_bytes(record.validator.public_key).verify(
                vote.signature, vote.message()
            )
            return True
        except Exception:
            return False

    def status(self, proposal_id: str) -> str:
        proposal = self.proposals.get(proposal_id)
        if proposal is None:
            raise ValueError("unknown proposal")
        approvals = sum(
            self.records[voter].stake
            for voter, vote in proposal.votes.items()
            if vote.approve and self.verify_vote(vote) and voter in self.records
        )
        return "approved" if approvals > self.total_stake * self.threshold else "pending"

    def slash(self, evidence: SlashingEvidence) -> bool:
        if self.slash_bps < 0 or self.slash_bps > 10_000:
            raise ValueError("slash_bps out of range")
        record = self.records.get(evidence.validator)
        if record is None or not record.active:
            return False
        try:
            Ed25519PublicKey.from_public_bytes(record.validator.public_key).verify(
                evidence.signature, evidence.message()
            )
        except Exception:
            return False
        record.stake = max(0, record.stake - record.stake * self.slash_bps // 10_000)
        if record.stake == 0:
            record.active = False
        return True

    def upgrade_activation_height(self, proposal_id: str, base_height: int, delay: int = 2016) -> int | None:
        proposal = self.proposals.get(proposal_id)
        if proposal is None or self.status(proposal_id) != "approved":
            return None
        return base_height + int(str(proposal.payload.get("activation_delay", delay)))
