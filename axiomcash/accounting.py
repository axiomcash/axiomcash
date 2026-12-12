"""Pluggable accounting, cache, and hot/cold payout services.

Production deployments can inject PostgreSQL/Redis-backed adapters through
the configuration object. The default in-memory adapters keep the prototype
runnable without external services.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Protocol


class AccountStore(Protocol):
    def record_share(self, worker: str, difficulty_bits: int, accepted: bool) -> None: ...

    def credit(self, worker: str, amount: int, reason: str) -> None: ...

    def balance(self, worker: str) -> int: ...

    def list_balances(self) -> dict[str, int]: ...


class JobCache(Protocol):
    def set(self, key: str, value: str, ttl_seconds: int = 300) -> None: ...

    def get(self, key: str) -> str | None: ...


@dataclass
class InMemoryAccounts:
    shares: dict[str, int] = field(default_factory=dict)
    balances: dict[str, int] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)

    def record_share(self, worker: str, difficulty_bits: int, accepted: bool) -> None:
        if accepted:
            self.shares[worker] = self.shares.get(worker, 0) + 2**difficulty_bits
        self.events.append({"type": "share", "worker": worker, "accepted": accepted})

    def credit(self, worker: str, amount: int, reason: str) -> None:
        self.balances[worker] = self.balances.get(worker, 0) + amount
        self.events.append({"type": "credit", "worker": worker, "amount": amount, "reason": reason})

    def balance(self, worker: str) -> int:
        return self.balances.get(worker, 0)

    def list_balances(self) -> dict[str, int]:
        return dict(self.balances)


@dataclass
class InMemoryJobCache:
    values: dict[str, str] = field(default_factory=dict)

    def set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        self.values[key] = value

    def get(self, key: str) -> str | None:
        return self.values.get(key)


class PostgresAccounts:
    """Thin PostgreSQL adapter; requires an injected DB-API connection."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS shares (
                    worker TEXT NOT NULL,
                    difficulty_bits INTEGER NOT NULL,
                    accepted BOOLEAN NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS balances (
                    worker TEXT PRIMARY KEY,
                    amount BIGINT NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger (
                    worker TEXT NOT NULL,
                    amount BIGINT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
        self.connection.commit()

    def record_share(self, worker: str, difficulty_bits: int, accepted: bool) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO shares (worker, difficulty_bits, accepted) VALUES (%s, %s, %s)",
                (worker, difficulty_bits, accepted),
            )
        self.connection.commit()

    def credit(self, worker: str, amount: int, reason: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO balances (worker, amount) VALUES (%s, %s) ON CONFLICT (worker) DO UPDATE SET amount = balances.amount + EXCLUDED.amount",
                (worker, amount),
            )
            cursor.execute(
                "INSERT INTO ledger (worker, amount, reason) VALUES (%s, %s, %s)",
                (worker, amount, reason),
            )
        self.connection.commit()

    def balance(self, worker: str) -> int:
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT amount FROM balances WHERE worker = %s", (worker,))
            row = cursor.fetchone()
        return int(row[0]) if row else 0

    def list_balances(self) -> dict[str, int]:
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT worker, amount FROM balances")
            return {str(row[0]): int(row[1]) for row in cursor.fetchall()}


class RedisJobCache:
    """Thin Redis adapter; requires an injected Redis client."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        self.client.setex(key, ttl_seconds, value)

    def get(self, key: str) -> str | None:
        value = self.client.get(key)
        return value.decode() if isinstance(value, bytes) else value


@dataclass(frozen=True)
class Payout:
    worker: str
    address: str
    amount: int
    state: str


class PayoutService:
    MINIMUM_PAYOUT = 10_000_000_000

    def __init__(self, accounts: AccountStore, hot_wallet_path: Path, cold_wallet_path: Path) -> None:
        self.accounts = accounts
        self.hot_wallet_path = Path(hot_wallet_path)
        self.cold_wallet_path = Path(cold_wallet_path)
        self.payouts: list[Payout] = []

    def request(self, worker: str, address: str, amount: int) -> Payout:
        if amount < self.MINIMUM_PAYOUT:
            raise ValueError("amount below minimum payout")
        if self.accounts.balance(worker) < amount:
            raise ValueError("insufficient worker balance")
        payout = Payout(worker, address, amount, "pending_approval")
        self.payouts.append(payout)
        return payout

    def approve(self, index: int) -> Payout:
        payout = self.payouts[index]
        self._replace_state(index, "approved")
        return Payout(payout.worker, payout.address, payout.amount, "approved")

    def broadcast(self, index: int) -> Payout:
        payout = self.payouts[index]
        if payout.state != "approved":
            raise ValueError("payout is not approved")
        self.accounts.credit(payout.worker, -payout.amount, f"payout:{payout.address}")
        self._replace_state(index, "broadcast")
        return Payout(payout.worker, payout.address, payout.amount, "broadcast")

    def _replace_state(self, index: int, state: str) -> None:
        old = self.payouts[index]
        self.payouts[index] = Payout(old.worker, old.address, old.amount, state)

    def cold_storage_report(self) -> dict[str, str]:
        return {
            "hot_wallet": str(self.hot_wallet_path),
            "cold_wallet": str(self.cold_wallet_path),
            "policy": "hot wallet pays rewards; cold wallet stores reserve; approval required before broadcast",
        }
