"""Worker authentication, share accounting, and payout settlement for the pool MVP."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from .consensus import ValidatorKey


@dataclass
class WorkerAccount:
    name: str
    public_key: bytes
    shares: int = 0
    accepted: int = 0
    rejected: int = 0
    last_submission: float = field(default_factory=time.time)


class WorkerRegistry:
    def __init__(self) -> None:
        self.workers: dict[str, WorkerAccount] = {}

    def register(self, name: str, key: ValidatorKey) -> WorkerAccount:
        account = WorkerAccount(name, key.public_key)
        self.workers[name] = account
        return account

    def authenticate(self, name: str, public_key: bytes) -> bool:
        account = self.workers.get(name)
        return bool(account and account.public_key == public_key)

    def record_share(self, name: str, accepted: bool, weight: int = 1) -> None:
        account = self.workers.get(name)
        if account is None:
            raise ValueError("unknown worker")
        if accepted:
            account.accepted += 1
            account.shares += weight
        else:
            account.rejected += 1
        account.last_submission = time.time()


@dataclass(frozen=True)
class Payout:
    worker: str
    amount: int

    def to_json(self) -> dict[str, object]:
        return {"worker": self.worker, "amount": self.amount}


class RewardSettlement:
    def __init__(self, registry: WorkerRegistry, method: str = "PPS") -> None:
        if method not in {"PPS", "PPLNS"}:
            raise ValueError("unsupported payout method")
        self.registry = registry
        self.method = method
        self.payouts: list[list[Payout]] = []
        self.window: list[tuple[str, int]] = []

    def settle(self, reward: int, fee_bps: int, window_size: int = 100) -> list[Payout]:
        distributable = reward * (10_000 - fee_bps) // 10_000
        if self.method == "PPS":
            total = sum(account.shares for account in self.registry.workers.values())
            if total == 0:
                return []
            payouts = [
                Payout(name, distributable * account.shares // total)
                for name, account in self.registry.workers.items()
                if account.shares
            ]
        else:
            total = sum(weight for _, weight in self.window)
            if total == 0:
                return []
            payouts = [
                Payout(name, distributable * weight // total)
                for name, weight in self.window
            ]
        self.payouts.append(payouts)
        return payouts

    def coinbase_outputs(
        self, reward: int, fee_bps: int, operator_address: str
    ) -> list[tuple[str, int]]:
        fee = reward * fee_bps // 10_000
        payouts = self.settle(reward, fee_bps)
        outputs = [(operator_address, reward - sum(item.amount for item in payouts) + fee)]
        outputs.extend(
            (name, amount)
            for item in payouts
            for name, amount in [(self._address_for_worker(item.worker), item.amount)]
        )
        return outputs

    @staticmethod
    def _address_for_worker(worker: str) -> str:
        return f"axc1pool:{worker}"

    def add_share_event(self, worker: str, weight: int = 1, window_size: int = 100) -> None:
        self.window.append((worker, weight))
        self.window = self.window[-window_size:]


def normalize_shares(counts: dict[str, int]) -> dict[str, float]:
    total = sum(counts.values())
    if total == 0:
        return {}
    return {name: count / total for name, count in counts.items()}


def score_shares(counts: dict[str, int]) -> dict[str, float]:
    return normalize_shares(counts)
