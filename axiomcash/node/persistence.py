"""SQLite-backed block and state persistence for the AxiomCash prototype."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from ..core.chain import Blockchain
from ..core.models import (
    ContractState,
    OutPoint,
    TxOutput,
    block_from_json,
    block_to_json,
    json_dumps,
    json_loads,
    tx_to_json,
)


class BlockStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self._create_tables()

    def close(self) -> None:
        self.connection.close()

    def _create_tables(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS blocks (
                height INTEGER PRIMARY KEY,
                hash TEXT NOT NULL UNIQUE,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS state (
                name TEXT PRIMARY KEY,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS transactions (
                txid TEXT PRIMARY KEY,
                height INTEGER NOT NULL,
                data TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS transactions_height ON transactions(height);
            """
        )
        self.connection.commit()

    @property
    def height(self) -> int:
        row = self.connection.execute("SELECT MAX(height) FROM blocks").fetchone()
        return -1 if row is None or row[0] is None else int(row[0])

    def save_state(self, chain: Blockchain) -> None:
        utxos = {
            f"{outpoint.txid}:{outpoint.index}": {
                "value": output.value,
                "address": output.address,
                "created_height": output.created_height,
                "nonce": output.nonce,
            }
            for outpoint, output in chain.utxos.items()
        }
        payload = {
            "chain_id": chain.chain_id,
            "difficulty_bits": chain.difficulty_bits,
            "total_minted": chain.total_minted,
            "nullifiers": sorted(item.hex() for item in chain.nullifiers),
            "commitments": sorted(item.hex() for item in chain.commitments),
            "spent_txids": sorted(chain.spent_txids),
            "coinbase_txids": sorted(chain.coinbase_txids),
            "utxos": utxos,
            "contracts": {
                name: {
                    "code": state.code.hex(),
                    "storage": state.storage,
                    "nonce": state.nonce,
                }
                for name, state in chain.contracts.items()
            },
        }
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO state(name, data) VALUES (?, ?)",
                ("chain", json_dumps(payload)),
            )

    def load_state(self, chain: Blockchain) -> bool:
        row = self.connection.execute(
            "SELECT data FROM state WHERE name = ?", ("chain",)
        ).fetchone()
        if row is None:
            return False
        payload = json_loads(row[0])
        chain.chain_id = str(payload["chain_id"])
        chain.difficulty_bits = int(payload["difficulty_bits"])
        chain.total_minted = int(payload["total_minted"])
        chain.nullifiers = {bytes.fromhex(item) for item in payload["nullifiers"]}
        chain.commitments = {bytes.fromhex(item) for item in payload["commitments"]}
        chain.spent_txids = set(payload["spent_txids"])
        chain.coinbase_txids = set(payload["coinbase_txids"])
        chain.utxos = {
            _split_outpoint(key): TxOutput(
                value=int(item["value"]),
                address=str(item["address"]),
                created_height=int(item["created_height"]),
                nonce=int(item["nonce"]),
            )
            for key, item in payload["utxos"].items()
        }
        chain.contracts = {
            name: ContractState(
                code=bytes.fromhex(item["code"]),
                storage=dict(item["storage"]),
                nonce=int(item["nonce"]),
            )
            for name, item in payload["contracts"].items()
        }
        return True

    def save_block(self, block: Any, height: int) -> None:
        payload = json_dumps(block_to_json(block))
        tx_rows = [
            (tx.txid, height, json_dumps(tx_to_json(tx)))
            for tx in block.transactions
        ]
        with self.connection:
            self.connection.execute(
                "INSERT INTO blocks(height, hash, data) VALUES (?, ?, ?)",
                (height, block.hash, payload),
            )
            for row in tx_rows:
                self.connection.execute(
                    "INSERT OR REPLACE INTO transactions(txid, height, data) VALUES (?, ?, ?)",
                    row,
                )

    def load_chain(self, chain: Blockchain) -> bool:
        rows = self.connection.execute("SELECT data FROM blocks ORDER BY height").fetchall()
        if not rows:
            return False
        loaded = [block_from_json(json_loads(row[0])) for row in rows]
        if loaded[0].header.height != 0:
            raise ValueError("stored chain does not start at genesis")
        for expected_height, block in enumerate(loaded):
            if block.header.height != expected_height:
                raise ValueError("stored chain height sequence is invalid")
            if expected_height and block.header.previous_hash != loaded[expected_height - 1].hash:
                raise ValueError("stored chain hash linkage is invalid")
        chain.blocks = loaded
        if not self.load_state(chain):
            raise ValueError("stored chain state is missing")
        return True

    def block(self, height: int) -> Any | None:
        row = self.connection.execute(
            "SELECT data FROM blocks WHERE height = ?", (height,)
        ).fetchone()
        return None if row is None else block_from_json(json_loads(row[0]))

    def blocks(self, limit: int = 20, offset: int = 0) -> list[Any]:
        rows = self.connection.execute(
            "SELECT data FROM blocks ORDER BY height DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [block_from_json(json_loads(row[0])) for row in rows]

    def transaction(self, txid: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT height, data FROM transactions WHERE txid = ?", (txid,)
        ).fetchone()
        if row is None:
            return None
        return {"height": int(row[0]), "transaction": json_loads(row[1])}

    def transactions_for_address(self, address: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT height, data FROM transactions ORDER BY height DESC"
        ).fetchall()
        results: list[dict[str, Any]] = []
        for height, data in rows:
            payload = json_loads(data)
            addresses = [output["address"] for output in payload["outputs"]]
            if address in addresses:
                results.append({"height": int(height), "transaction": payload})
            if len(results) >= limit:
                break
        return results


def _split_outpoint(key: str) -> OutPoint:
    txid, index = key.rsplit(":", 1)
    return OutPoint(txid, int(index))
