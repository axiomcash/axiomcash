"""Proof-of-work attack monitoring, weak-subjectivity checkpoints, and PQ PoW candidate."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import math
import time

from .core.chain import Blockchain
from .core.crypto import hash_256
from .core.models import canonical_json


DOMAIN_CHECKPOINT = b"axiomcash:checkpoint:v1"
DOMAIN_POW = b"axiomcash:pow:v1"


@dataclass(frozen=True)
class ChainSample:
    height: int
    hash: str
    work: int
    timestamp: float = field(default_factory=time.time)


@dataclass(frozen=True)
class ReorgReport:
    depth: int
    lost_work: int
    suspect: bool
    reason: str

    def to_json(self) -> dict[str, object]:
        return {
            "depth": self.depth,
            "lost_work": self.lost_work,
            "suspect": self.suspect,
            "reason": self.reason,
        }


class ReorgMonitor:
    def __init__(self, max_depth: int = 6, work_ratio: float = 1.5) -> None:
        self.max_depth = max_depth
        self.work_ratio = work_ratio
        self.samples: dict[int, ChainSample] = {}

    @staticmethod
    def _work(difficulty_bits: int) -> int:
        return 1 << max(0, 256 - difficulty_bits)

    def observe(self, chain: Blockchain) -> None:
        for block in chain.blocks:
            height = block.header.height
            sample = ChainSample(height, block.hash, self._work(block.header.difficulty_bits))
            existing = self.samples.get(height)
            if existing is None or existing.work < sample.work:
                self.samples[height] = sample

    def report(self, chain: Blockchain) -> ReorgReport:
        tip = chain.tip
        previous = self.samples.get(tip.header.height)
        if previous is None or previous.hash == tip.hash:
            return ReorgReport(0, 0, False, "no conflicting chain observed")
        replacement_work = self._work(tip.header.difficulty_bits)
        lost_work = max(0, previous.work - replacement_work)
        suspect = previous.hash != tip.hash
        reason = "conflicting-tip-higher-work" if not suspect else "reorg-shorter-or-lower-work"
        return ReorgReport(
            depth=max(0, previous.height - tip.header.height),
            lost_work=lost_work,
            suspect=suspect,
            reason=reason,
        )


@dataclass(frozen=True)
class Checkpoint:
    height: int
    block_hash: str
    signer: str
    signature: bytes

    def message(self) -> bytes:
        return hash_256(DOMAIN_CHECKPOINT, self.height, self.block_hash, self.signer)

    def to_json(self) -> dict[str, object]:
        return {
            "height": self.height,
            "block_hash": self.block_hash,
            "signer": self.signer,
            "signature": self.signature.hex(),
        }


class CheckpointGuard:
    def __init__(self) -> None:
        self.checkpoints: dict[int, Checkpoint] = {}

    def add(self, checkpoint: Checkpoint, verify: object) -> bool:
        if callable(verify) and not verify(checkpoint.message(), checkpoint.signature):
            return False
        existing = self.checkpoints.get(checkpoint.height)
        if existing is not None and existing.block_hash != checkpoint.block_hash:
            return False
        self.checkpoints[checkpoint.height] = checkpoint
        return True

    def protects(self, height: int, block_hash: str) -> bool:
        checkpoint = self.checkpoints.get(height)
        return bool(checkpoint and hmac.compare_digest(checkpoint.block_hash, block_hash))

    def reject_reorg(self, chain: Blockchain) -> bool:
        for height, checkpoint in self.checkpoints.items():
            if height >= chain.height:
                continue
            block = chain.blocks[height]
            if not hmac.compare_digest(block.hash, checkpoint.block_hash):
                return True
        return False


def quantum_search_speedup(bits: int) -> dict[str, object]:
    if bits < 1:
        raise ValueError("bits must be positive")
    classical = 2**bits
    grover = int(math.sqrt(classical))
    return {
        "bits": bits,
        "classical_operations": classical,
        "grover_operations": grover,
        "speedup": classical / max(1, grover),
    }


def pq_pow_candidate(
    challenge: bytes,
    nonce: int,
    memory_words: int = 4096,
    rounds: int = 4,
) -> bytes:
    """SHAKE-based memory-hard PoW candidate for research benchmarking."""
    if memory_words < 2 or rounds < 1:
        raise ValueError("invalid PoW parameters")
    state = [int.from_bytes(hashlib.shake_256(challenge + str(nonce).encode()).digest(8), "big") for _ in range(memory_words)]
    for _ in range(rounds):
        for index in range(1, memory_words):
            reference = state[index - 1] % index
            state[index] = (state[index] + state[reference]) % (1 << 64)
    return hashlib.shake_256(canonical_json(state)).digest(32)
