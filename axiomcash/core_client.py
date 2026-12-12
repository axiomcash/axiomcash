"""Bitcoin-Core-like local client facade for the Python reference implementation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .consensus_harness import export_consensus_vectors
from .core.chain import Blockchain, ValidationError
from .core.crypto import address_from_public_key, generate_keypair
from .core.models import block_from_json, block_to_json, canonical_json, tx_to_json, _tx_from_json
from .interop import build_vectors, check_vectors
from .node import BlockStore, Mempool
from .p2p import P2PNode
from .wallet import Wallet


class CoreClient:
    def __init__(self, db_path: str | Path, difficulty_bits: int = 4, chain_id: str | None = None) -> None:
        self.db_path = Path(db_path)
        self.chain = Blockchain(difficulty_bits=difficulty_bits, chain_id=chain_id) if chain_id else Blockchain(difficulty_bits=difficulty_bits)
        self.store = BlockStore(str(self.db_path))
        self.mempool = Mempool(self.chain)
        if not self.store.load_chain(self.chain):
            self.store.connection.execute("DELETE FROM blocks")
            self.store.connection.execute("DELETE FROM transactions")
            self.store.connection.execute("DELETE FROM state")
            self.store.connection.commit()
            self.store.save_block(self.chain.tip, 0)
            self.store.save_state(self.chain)

    def status(self) -> dict[str, Any]:
        return {
            "client": "axiomcash-core-py",
            "height": self.chain.height,
            "tip_hash": self.chain.tip.hash,
            "state_root": self.chain.state_root(),
            "mempool": len(self.mempool.transactions()),
            "issuance": self.chain.total_minted,
        }

    def mine(self, miner_address: str, blocks: int = 1) -> list[dict[str, str]]:
        mined: list[dict[str, str]] = []
        for _ in range(blocks):
            pending = self.mempool.transactions()
            block, _ = self.chain.mine_block(miner_address, transactions=pending)
            for tx in pending:
                self.mempool.remove(tx.txid)
            self.mempool.revalidate()
            self.store.save_block(block, self.chain.height)
            self.store.save_state(self.chain)
            mined.append({"height": str(block.header.height), "hash": block.hash})
        return mined

    def submit_block(self, block: Any) -> dict[str, Any]:
        payload = block_to_json(block) if not isinstance(block, dict) else block
        try:
            decoded = block_from_json(payload)
            self.chain.apply_block(decoded)
            self.store.save_block(decoded, self.chain.height)
            self.store.save_state(self.chain)
            for tx in decoded.transactions[1:]:
                self.mempool.remove(tx.txid)
            self.mempool.revalidate()
            return {"accepted": True, "hash": decoded.hash, "height": self.chain.height}
        except (ValidationError, ValueError, KeyError) as exc:
            return {"accepted": False, "error": str(exc)}

    def submit_raw_transaction(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self.broadcast_transaction(_tx_from_json(payload))
        except (ValueError, KeyError) as exc:
            return {"accepted": False, "error": str(exc)}

    def create_wallet(self, path: str | Path, password: str) -> dict[str, Any]:
        wallet = Wallet.generate()
        wallet.save(path, password)
        return wallet.describe()

    def broadcast_transaction(self, transaction: Any) -> dict[str, Any]:
        try:
            self.mempool.add(transaction)
            return {"accepted": True, "txid": transaction.txid}
        except ValidationError as exc:
            return {"accepted": False, "error": str(exc)}

    def export_vectors(self, path: str | Path) -> dict[str, Any]:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {**build_vectors(), **export_consensus_vectors()}
        destination.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        return {"path": str(destination), "kind": payload["kind"]}

    def verify_vectors(self, path: str | Path) -> dict[str, Any]:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        report = check_vectors(payload)
        return report.to_json()

    async def start_p2p(self, host: str = "127.0.0.1", port: int = 0) -> int:
        node = P2PNode(self.chain, self.mempool, host=host, port=port)
        return await node.start()

    def close(self) -> None:
        self.store.close()
