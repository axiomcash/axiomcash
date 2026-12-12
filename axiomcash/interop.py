"""Cross-client golden vectors and compatibility checks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .core.chain import Blockchain
from .core.crypto import address_from_public_key, generate_keypair, merkle_root
from .core.models import (
    BlockHeader,
    Transaction,
    TxInput,
    TxOutput,
    canonical_json,
    OutPoint,
    tx_to_json,
)

VECTOR_KIND = "axiomcash.interop.vectors.v1"
CLIENT_KIND = "axiomcash.client.v1"


def _genesis_hash() -> str:
    return Blockchain(difficulty_bits=4).tip.hash


def build_vectors() -> dict[str, object]:
    key = generate_keypair(b"interop-vector")
    address = address_from_public_key(key.public_key, key.algorithm_id)
    tx = Transaction(
        inputs=(
            TxInput(
                outpoint=OutPoint("11" * 32, 0),
                public_key=key.public_key,
                signature=b"\x00" * 64,
                algorithm_id=key.algorithm_id,
            ),
        ),
        outputs=(TxOutput(value=1234, address=address, created_height=1),),
        fee=7,
        version=2,
        chain_id="axiomcash-mainnet-prototype-v1",
        nonce=3,
    )
    header = BlockHeader(
        version=1,
        height=1,
        previous_hash=_genesis_hash(),
        merkle_root=merkle_root([tx.txid.encode()]).hex(),
        timestamp=600,
        difficulty_bits=4,
        nonce=42,
    )
    return {
        "kind": VECTOR_KIND,
        "address": address,
        "transaction": tx_to_json(tx),
        "transaction_id": tx.txid,
        "canonical_transaction_bytes": tx.serialize().hex(),
        "header": json.loads(canonical_json(header.__dict__)),
        "header_hash": header.hash,
    }


def save_vectors(path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(build_vectors(), sort_keys=True, indent=2), encoding="utf-8"
    )
    return destination


@dataclass
class CompatibilityReport:
    supported: bool
    mismatches: list[str]
    expected: dict[str, object] | None = None

    def to_json(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "supported": self.supported,
            "mismatches": self.mismatches,
        }
        return payload


def client_identity(name: str, version: str = "0.1.0") -> dict[str, str]:
    return {"kind": CLIENT_KIND, "name": name, "version": version}


def verify_client_identity(payload: dict[str, object]) -> bool:
    return (
        payload.get("kind") == CLIENT_KIND
        and bool(payload.get("name"))
        and bool(payload.get("version"))
    )


def check_vectors(payload: dict[str, object]) -> CompatibilityReport:

    mismatches: list[str] = []
    if payload.get("kind") != VECTOR_KIND:
        mismatches.append("unsupported vector kind")
    from .core.models import _tx_from_json

    expected: dict[str, object] = {}
    tx_data = payload.get("transaction")
    if isinstance(tx_data, dict):
        tx = _tx_from_json(tx_data)
        expected = {
            "address": address_from_public_key(
                tx.inputs[0].public_key, tx.inputs[0].algorithm_id
            ),
            "transaction_id": tx.txid,
            "canonical_transaction_bytes": tx.serialize().hex(),
        }
        if tx.txid != payload.get("transaction_id"):
            mismatches.append("transaction roundtrip id mismatch")
        if tx.serialize().hex() != payload.get("canonical_transaction_bytes"):
            mismatches.append("canonical transaction bytes mismatch")
        if expected["address"] != payload.get("address"):
            mismatches.append("address mismatch")
    header_data = payload.get("header")
    if isinstance(header_data, dict):
        header = BlockHeader(**header_data)
        expected["header_hash"] = header.hash
        expected["header"] = header.__dict__
        if header.hash != payload.get("header_hash"):
            mismatches.append("header hash mismatch")
    return CompatibilityReport(not mismatches, mismatches, expected)
