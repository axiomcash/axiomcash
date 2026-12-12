"""Desktop service layer for the AxiomCash full-node wallet application."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
from typing import Any

from .core.chain import ValidationError
from .core.crypto import decode_address
from .core.config import UNITS_PER_COIN
from .core_client import CoreClient
from .p2p import P2PNode
from .wallet import Wallet


@dataclass(frozen=True)
class DesktopConfig:
    data_dir: Path
    faucet_address: str = "axc1pq023cb255d0351af468c7fbad647eb1fa57e86e73f464cf1b46"

    @property
    def chain_db(self) -> Path:
        return self.data_dir / "chain.sqlite3"

    @property
    def wallet_file(self) -> Path:
        return self.data_dir / "wallet.dat"

    @classmethod
    def default(cls) -> "DesktopConfig":
        appdata = Path.home() / "AppData" / "Roaming" if Path.home().name else Path.home()
        return cls(appdata / "AxiomCashCore")


class DesktopNode:
    def __init__(self, config: DesktopConfig | None = None) -> None:
        self.config = config or DesktopConfig.default()
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self.client = CoreClient(self.config.chain_db)
        self._p2p_loop: asyncio.AbstractEventLoop | None = None
        self._p2p_task: asyncio.Task[int] | None = None
        self._p2p_node: P2PNode | None = None
        self.wallet: Wallet | None = None
        if self.config.wallet_file.exists():
            self.wallet = None

    def status(self) -> dict[str, Any]:
        status = self.client.status()
        status["wallet_loaded"] = self.wallet is not None
        status["wallet_address"] = self.wallet.address if self.wallet else ""
        return status

    def create_wallet(self, password: str, backup_path: str | Path | None = None) -> dict[str, Any]:
        if not password:
            raise ValidationError("password is required")
        wallet = Wallet.generate()
        wallet.save(self.config.wallet_file, password)
        self.wallet = wallet
        result: dict[str, Any] = wallet.describe()
        if backup_path is not None:
            result["backup"] = self.backup_wallet(backup_path)
        return result

    def load_wallet(self, password: str, path: str | Path | None = None) -> dict[str, Any]:
        source = Path(path) if path else self.config.wallet_file
        wallet = Wallet.load(source, password)
        if path is None:
            self.wallet = wallet
        return wallet.describe()

    def backup_wallet(self, destination: str | Path) -> dict[str, Any]:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.config.wallet_file, target)
        return {"path": str(target), "bytes": target.stat().st_size}

    def restore_wallet(self, source: str | Path, password: str) -> dict[str, Any]:
        origin = Path(source)
        restored = Wallet.load(origin, password)
        restored.save(self.config.wallet_file, password)
        self.wallet = restored
        return restored.describe()

    def balance(self) -> int:
        if self.wallet is None:
            raise ValidationError("no wallet loaded")
        return self.client.chain.balance(self.wallet.address)

    def send(self, recipient: str, amount_coins: float, fee_coins: float = 0.00001) -> dict[str, Any]:
        if self.wallet is None:
            raise ValidationError("no wallet loaded")
        recipient = recipient.strip()
        try:
            decode_address(recipient)
        except Exception:
            raise ValidationError("recipient address is invalid")
        if amount_coins <= 0:
            raise ValidationError("amount must be positive")
        value = int(round(amount_coins * UNITS_PER_COIN))
        if value <= 0:
            raise ValidationError("amount is too small")
        fee = int(round(fee_coins * UNITS_PER_COIN))
        if fee < 0:
            raise ValidationError("fee must be non-negative")
        transaction = self.wallet.build_transaction(
            self.client.chain, recipient, value, fee=fee
        )
        return self.client.broadcast_transaction(transaction)

    def mine(self, blocks: int = 1) -> list[dict[str, str]]:
        if self.wallet is None:
            raise ValidationError("no wallet loaded")
        if blocks < 1 or blocks > 100:
            raise ValidationError("block count must be between 1 and 100")
        return self.client.mine(self.wallet.address, blocks)

    def fund_wallet(self, blocks: int = 101) -> list[dict[str, str]]:
        if self.wallet is None:
            raise ValidationError("no wallet loaded")
        if blocks < 1 or blocks > 1000:
            raise ValidationError("block count must be between 1 and 1000")
        return self.client.mine(self.wallet.address, blocks)


    def start_p2p(self, host: str = "127.0.0.1", port: int = 0) -> int:
        if self._p2p_task is not None and not self._p2p_task.done():
            raise ValidationError("local P2P listener is already running")
        self._p2p_loop = asyncio.new_event_loop()
        self._p2p_node = P2PNode(self.client.chain, self.client.mempool, host=host, port=port)
        self._p2p_task = self._p2p_loop.create_task(self._p2p_node.start())
        return self._p2p_loop.run_until_complete(self._p2p_task)

    def export_vectors(self, destination: str | Path) -> dict[str, Any]:
        return self.client.export_vectors(destination)

    def verify_vectors(self, source: str | Path) -> dict[str, Any]:
        return self.client.verify_vectors(source)

    def close(self) -> None:
        if self._p2p_node is not None and self._p2p_node.server is not None:
            self._p2p_node.server.close()
        if self._p2p_task is not None:
            self._p2p_task.cancel()
        if self._p2p_loop is not None:
            try:
                pending = asyncio.all_tasks(self._p2p_loop)
                for task in pending:
                    task.cancel()
                self._p2p_loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                self._p2p_loop.run_until_complete(asyncio.sleep(0.05))
            finally:
                self._p2p_loop.close()
        self.client.close()

    def to_json(self) -> str:
        return json.dumps(self.status(), sort_keys=True, indent=2)
