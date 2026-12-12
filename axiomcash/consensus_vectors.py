"""Block-level, fully reproducible consensus vectors for release gates."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .core.chain import Blockchain
from .core.config import TARGET_BLOCK_TIME_SECONDS
from .core.models import DOMAIN_TX_BYTES
from .core.crypto import hash_256
from .core.models import canonical_json, block_to_json

DEFAULT_MINER_ADDRESS = "axc1pq023cb255d0351af468c7fbad647eb1fa57e86e73f464cf1b46"


def _genesis(difficulty_bits: int) -> dict[str, object]:
    chain = Blockchain(difficulty_bits=difficulty_bits)
    return {
        "hash": chain.tip.hash,
        "state_root": chain.state_root(),
        "difficulty_bits": difficulty_bits,
    }


def build_block_vectors() -> dict[str, object]:
    chain = Blockchain(difficulty_bits=4)
    blocks: list[dict[str, object]] = []
    for height in range(1, 6):
        timestamp = height * TARGET_BLOCK_TIME_SECONDS
        block, _ = chain.mine_block(DEFAULT_MINER_ADDRESS, timestamp=timestamp)
        blocks.append(
            {
                "height": height,
                "timestamp": timestamp,
                "difficulty_bits": block.header.difficulty_bits,
                "nonce": block.header.nonce,
                "previous_hash": block.header.previous_hash,
                "merkle_root": block.header.merkle_root,
                "header_hash": block.hash,
                "txids": [tx.txid for tx in block.transactions],
                "coinbase_reward": sum(
                    output.value for output in block.transactions[0].outputs
                ),
                "state_root": chain.state_root(),
                "issuance": chain.total_minted,
            }
        )
    return {
        "kind": "axiomcash.consensus.vectors.v2",
        "chain_id": chain.chain_id,
        "miner_address": DEFAULT_MINER_ADDRESS,
        "genesis": {
            "bits4": _genesis(4),
            "bits6": _genesis(6),
        },
        "blocks": blocks,
        "tip_hash": chain.tip.hash,
        "tip_state_root": chain.state_root(),
        "issuance": chain.total_minted,
    }


def write_block_vectors(path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = build_block_vectors()
    destination.write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return destination


def vector_fingerprint(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def verify_block_vectors(payload: dict[str, object]) -> tuple[bool, list[str]]:
    mismatches: list[str] = []
    if payload.get("kind") != "axiomcash.consensus.vectors.v2":
        return False, ["unsupported vector kind"]

    miner = str(payload.get("miner_address", ""))
    chain_id = str(payload.get("chain_id", ""))
    genesis = payload.get("genesis") or {}
    bits4 = genesis.get("bits4") or {}  # type: ignore[union-attr]
    previous = str(bits4.get("hash", ""))  # type: ignore[union-attr]
    issuance = 0
    utxos: dict[tuple[str, int], tuple[int, str, int]] = {}
    state_root = ""

    for expected in payload.get("blocks", []):  # type: ignore[union-attr]
        height = int(expected["height"])
        reward = int(expected["coinbase_reward"])
        tx_payload = canonical_json(
            {
                "version": 2,
                "chain_id": chain_id,
                "nonce": 0,
                "lock_time": 0,
                "coinbase_height": height,
                "outputs": [
                    {
                        "value": reward,
                        "address": miner,
                        "created_height": height,
                        "nonce": 0,
                    }
                ],
                "shielded_outputs": [],
                "fee": 0,
            }
        )
        txid = hash_256(DOMAIN_TX_BYTES, tx_payload).hex()
        if txid != str(expected["txids"][0]):
            mismatches.append(f"height-{height}:txid")

        merkle = hash_256(b"axiomcash:tx:v1", txid.encode()).hex()
        if merkle != str(expected["merkle_root"]):
            mismatches.append(f"height-{height}:merkle")

        header = canonical_json(
            {
                "version": 1,
                "height": height,
                "previous_hash": previous,
                "merkle_root": merkle,
                "timestamp": int(expected["timestamp"]),
                "difficulty_bits": int(expected["difficulty_bits"]),
                "nonce": int(expected["nonce"]),
            }
        )
        header_hash = hash_256(b"axiomcash:block:header", header).hex()
        if header_hash != str(expected["header_hash"]):
            mismatches.append(f"height-{height}:header")
        difficulty_bits = int(expected["difficulty_bits"])
        full_bytes = difficulty_bits // 8
        remainder = difficulty_bits % 8
        target_prefix = bytes([0] * full_bytes)
        if remainder:
            target_prefix += bytes([0xFF << (8 - remainder) & 0xFF])
        if not bytes.fromhex(header_hash).startswith(target_prefix):
            mismatches.append(f"height-{height}:pow")
        if str(expected["previous_hash"]) != previous:
            mismatches.append(f"height-{height}:previous")

        outpoint = (txid, 0)
        utxos[outpoint] = (reward, miner, height)
        issuance += reward
        state_payload = canonical_json(
            {
                "utxos": [
                    [txid_value, index, value, address, created]
                    for (txid_value, index), (value, address, created) in sorted(utxos.items())
                ],
                "nullifiers": [],
                "commitments": [],
                "spent_txids": [],
                "coinbase_txids": sorted(item[0] for item in utxos),
                "contracts": {},
            }
        )
        state_root = hash_256(state_payload).hex()
        if state_root != str(expected["state_root"]):
            mismatches.append(f"height-{height}:state_root")
        if issuance != int(expected["issuance"]):
            mismatches.append(f"height-{height}:issuance")
        previous = header_hash

    if previous != payload.get("tip_hash"):
        mismatches.append("tip_hash")
    if issuance != int(payload.get("issuance", -1)):
        mismatches.append("final_issuance")
    if state_root != payload.get("tip_state_root"):
        mismatches.append("tip_state_root")
    return not mismatches, mismatches
