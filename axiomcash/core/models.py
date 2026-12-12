"""Serializable protocol objects."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from typing import Any

from .crypto import DOMAIN_NULLIFIER, DOMAIN_NOTE, hash_256

DOMAIN_TX_BYTES = b"axiomcash:transaction:v2"


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class OutPoint:
    txid: str
    index: int

    def serialize(self) -> bytes:
        return canonical_json(asdict(self))


@dataclass(frozen=True)
class TxInput:
    outpoint: OutPoint
    public_key: bytes
    signature: bytes
    algorithm_id: int

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "outpoint": asdict(self.outpoint),
                "public_key": self.public_key.hex(),
                "signature": self.signature.hex(),
                "algorithm_id": self.algorithm_id,
            }
        )


@dataclass(frozen=True)
class TxOutput:
    value: int
    address: str
    created_height: int = 0
    nonce: int = 0

    def serialize(self) -> bytes:
        return canonical_json(asdict(self))


@dataclass(frozen=True)
class ShieldedSpend:
    commitment: bytes
    nullifier: bytes
    proof: bytes
    value: int = 0

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "commitment": self.commitment.hex(),
                "nullifier": self.nullifier.hex(),
                "proof": self.proof.hex(),
                "value": self.value,
            }
        )


@dataclass(frozen=True)
class ShieldedOutput:
    commitment: bytes
    encrypted_note: bytes
    kem_ciphertext: bytes = b""

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "commitment": self.commitment.hex(),
                "encrypted_note": self.encrypted_note.hex(),
                "kem_ciphertext": self.kem_ciphertext.hex(),
            }
        )


@dataclass(frozen=True)
class ContractCall:
    contract: str
    method: str
    payload: bytes = b""
    gas_limit: int = 0

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "contract": self.contract,
                "method": self.method,
                "payload": self.payload.hex(),
                "gas_limit": self.gas_limit,
            }
        )


@dataclass(frozen=True)
class Transaction:
    inputs: tuple[TxInput, ...] = ()
    outputs: tuple[TxOutput, ...] = ()
    shielded_spends: tuple[ShieldedSpend, ...] = ()
    shielded_outputs: tuple[ShieldedOutput, ...] = ()
    contract_call: ContractCall | None = None
    fee: int = 0
    version: int = 2
    chain_id: str = "axiomcash-mainnet-prototype-v1"
    nonce: int = 0
    lock_time: int = 0
    coinbase_height: int | None = None

    @property
    def txid(self) -> str:
        return self.core_txid

    @property
    def core_txid(self) -> str:
        return hash_256(
            DOMAIN_TX_BYTES,
            canonical_json(
                {
                    "version": self.version,
                    "chain_id": self.chain_id,
                    "nonce": self.nonce,
                    "lock_time": self.lock_time,
                    "coinbase_height": self.coinbase_height,
                    "outputs": [asdict(item) for item in self.outputs],
                    "shielded_outputs": [item.serialize() for item in self.shielded_outputs],
                    "fee": self.fee,
                }
            ),
        ).hex()

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "version": self.version,
                "chain_id": self.chain_id,
                "nonce": self.nonce,
                "lock_time": self.lock_time,
                "coinbase_height": self.coinbase_height,
                "inputs": [
                    {
                        "outpoint": asdict(item.outpoint),
                        "public_key": item.public_key.hex(),
                        "signature": item.signature.hex(),
                        "algorithm_id": item.algorithm_id,
                    }
                    for item in self.inputs
                ],
                "outputs": [asdict(item) for item in self.outputs],
                "shielded_spends": [
                    {
                        "commitment": item.commitment.hex(),
                        "nullifier": item.nullifier.hex(),
                        "proof": item.proof.hex(),
                        "value": item.value,
                    }
                    for item in self.shielded_spends
                ],
                "shielded_outputs": [item.serialize() for item in self.shielded_outputs],
                "contract_call": (
                    {
                        "contract": self.contract_call.contract,
                        "method": self.contract_call.method,
                        "payload": self.contract_call.payload.hex(),
                        "gas_limit": self.contract_call.gas_limit,
                    }
                    if self.contract_call
                    else None
                ),
                "fee": self.fee,
            }
        )


@dataclass(frozen=True)
class BlockHeader:
    version: int
    height: int
    previous_hash: str
    merkle_root: str
    timestamp: int
    difficulty_bits: int
    nonce: int

    def serialize(self) -> bytes:
        return canonical_json(asdict(self))

    @property
    def hash(self) -> str:
        return hash_256(b"axiomcash:block:header", self.serialize()).hex()


@dataclass
class Block:
    header: BlockHeader
    transactions: tuple[Transaction, ...] = field(default_factory=tuple)

    @property
    def hash(self) -> str:
        return self.header.hash


@dataclass(frozen=True)
class ShieldedNote:
    recipient: str
    value: int
    randomness: bytes
    memo: bytes = b""

    @property
    def commitment(self) -> bytes:
        return hash_256(
            DOMAIN_NOTE,
            self.recipient,
            self.value,
            self.randomness,
            self.memo,
        )


@dataclass(frozen=True)
class SpendProof:
    nullifier: bytes
    proof: bytes

    @classmethod
    def create(cls, spending_key: bytes, commitment: bytes) -> "SpendProof":
        nullifier = hash_256(DOMAIN_NULLIFIER, spending_key, commitment)
        proof = hash_256(b"axiomcash:proof:placeholder", nullifier, commitment)
        return cls(nullifier=nullifier, proof=proof)


@dataclass(frozen=True)
class ContractState:
    code: bytes
    storage: dict[str, int] = field(default_factory=dict)
    nonce: int = 0

    def serialize(self) -> bytes:
        return canonical_json(
            {
                "code": self.code.hex(),
                "storage": self.storage,
                "nonce": self.nonce,
            }
        )


def _tx_from_json(data: dict[str, Any]) -> Transaction:
    if data.get("_kind") != "axiomcash.transaction.v1":
        raise ValueError("unsupported transaction json")
    return Transaction(
        inputs=tuple(
            TxInput(
                outpoint=OutPoint(
                    str(item["outpoint"]["txid"]), int(item["outpoint"]["index"])
                ),
                public_key=bytes.fromhex(item["public_key"]),
                signature=bytes.fromhex(item["signature"]),
                algorithm_id=int(item["algorithm_id"]),
            )
            for item in data["inputs"]
        ),
        outputs=tuple(
            TxOutput(
                value=int(item["value"]),
                address=str(item["address"]),
                created_height=int(item.get("created_height", 0)),
                nonce=int(item.get("nonce", 0)),
            )
            for item in data["outputs"]
        ),
        shielded_spends=tuple(
            ShieldedSpend(
                commitment=bytes.fromhex(item["commitment"]),
                nullifier=bytes.fromhex(item["nullifier"]),
                proof=bytes.fromhex(item["proof"]),
                value=int(item.get("value", 0)),
            )
            for item in data["shielded_spends"]
        ),
        shielded_outputs=tuple(
            ShieldedOutput(
                commitment=bytes.fromhex(item["commitment"]),
                encrypted_note=bytes.fromhex(item["encrypted_note"]),
                kem_ciphertext=bytes.fromhex(item.get("kem_ciphertext", "")),
            )
            for item in data["shielded_outputs"]
        ),
        contract_call=(
            ContractCall(
                contract=str(call["contract"]),
                method=str(call["method"]),
                payload=bytes.fromhex(call["payload"]),
                gas_limit=int(call["gas_limit"]),
            )
            if (call := data.get("contract_call")) is not None
            else None
        ),
        fee=int(data["fee"]),
        version=int(data["version"]),
        chain_id=str(data["chain_id"]),
        nonce=int(data["nonce"]),
        lock_time=int(data["lock_time"]),
        coinbase_height=data.get("coinbase_height"),
    )


def tx_to_json(tx: Transaction) -> dict[str, Any]:
    return {
        "_kind": "axiomcash.transaction.v1",
        "txid": tx.txid,
        "version": tx.version,
        "chain_id": tx.chain_id,
        "nonce": tx.nonce,
        "lock_time": tx.lock_time,
        "coinbase_height": tx.coinbase_height,
        "inputs": [
            {
                "outpoint": asdict(item.outpoint),
                "public_key": item.public_key.hex(),
                "signature": item.signature.hex(),
                "algorithm_id": item.algorithm_id,
            }
            for item in tx.inputs
        ],
        "outputs": [asdict(item) for item in tx.outputs],
        "shielded_spends": [
            {
                "commitment": item.commitment.hex(),
                "nullifier": item.nullifier.hex(),
                "proof": item.proof.hex(),
                "value": item.value,
            }
            for item in tx.shielded_spends
        ],
        "shielded_outputs": [
            {
                "commitment": item.commitment.hex(),
                "encrypted_note": item.encrypted_note.hex(),
                "kem_ciphertext": item.kem_ciphertext.hex(),
            }
            for item in tx.shielded_outputs
        ],
        "contract_call": (
            {
                "contract": tx.contract_call.contract,
                "method": tx.contract_call.method,
                "payload": tx.contract_call.payload.hex(),
                "gas_limit": tx.contract_call.gas_limit,
            }
            if tx.contract_call is not None
            else None
        ),
        "fee": tx.fee,
    }


def block_to_json(block: Block) -> dict[str, Any]:
    return {
        "_kind": "axiomcash.block.v1",
        "hash": block.hash,
        "header": asdict(block.header),
        "transactions": [tx_to_json(tx) for tx in block.transactions],
    }


def block_from_json(data: dict[str, Any]) -> Block:
    if data.get("_kind") != "axiomcash.block.v1":
        raise ValueError("unsupported block json")
    header_data = data["header"]
    return Block(
        header=BlockHeader(
            version=int(header_data["version"]),
            height=int(header_data["height"]),
            previous_hash=str(header_data["previous_hash"]),
            merkle_root=str(header_data["merkle_root"]),
            timestamp=int(header_data["timestamp"]),
            difficulty_bits=int(header_data["difficulty_bits"]),
            nonce=int(header_data["nonce"]),
        ),
        transactions=tuple(_tx_from_json(item) for item in data["transactions"]),
    )


def json_dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def json_loads(value: str) -> Any:
    return json.loads(value)
