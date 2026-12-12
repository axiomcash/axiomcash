"""Cross-client consensus vector harness for deterministic state-transition checks."""

from __future__ import annotations

from dataclasses import dataclass

from .core.chain import Blockchain
from .core.crypto import address_from_public_key, generate_keypair
from .core.models import canonical_json


@dataclass(frozen=True)
class ConsensusVector:
    name: str
    blocks: int
    difficulty_bits: int
    miner_seed: bytes
    seed: bytes

    def run(self) -> dict[str, str]:
        chain = Blockchain(difficulty_bits=self.difficulty_bits)
        chain.prng_state = int.from_bytes(self.seed, "big") or 1
        key = generate_keypair(self.miner_seed)
        address = address_from_public_key(key.public_key, key.algorithm_id)
        for _ in range(self.blocks):
            chain.mine_block(address)
        return {
            "name": self.name,
            "height": str(chain.height),
            "tip_hash": chain.tip.hash,
            "tip_state_root": chain.state_root(),
            "issuance": str(chain.total_minted),
        }


def default_consensus_vectors() -> list[ConsensusVector]:
    return [
        ConsensusVector("genesis-only", 0, 4, b"miner-a", b"\x01" * 32),
        ConsensusVector("two-blocks", 2, 4, b"miner-b", b"\x02" * 32),
        ConsensusVector("five-blocks", 5, 6, b"miner-c", b"\x03" * 32),
    ]


def run_consensus_vectors(vectors: list[ConsensusVector] | None = None) -> list[dict[str, str]]:
    return [vector.run() for vector in (vectors or default_consensus_vectors())]


def compare_client_results(left: list[dict[str, str]], right: list[dict[str, str]]) -> tuple[bool, list[str]]:
    mismatches: list[str] = []
    if len(left) != len(right):
        mismatches.append("vector count mismatch")
    for a, b in zip(left, right):
        for field in ("name", "height", "tip_hash", "tip_state_root", "issuance"):
            if a.get(field) != b.get(field):
                mismatches.append(f"{a.get('name', '?')}:{field}")
    return not mismatches, mismatches

def export_consensus_vectors() -> dict[str, object]:
    return {
        "kind": "axiomcash.consensus.vectors.v1",
        "vectors": run_consensus_vectors(),
        "genesis_hash": Blockchain(difficulty_bits=4).tip.hash,
        "genesis_state_root": Blockchain(difficulty_bits=4).state_root(),
    }
