"""Operational metrics and health checks for prototype nodes and pools."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import time


@dataclass
class Counter:
    value: int = 0

    def inc(self, amount: int = 1) -> None:
        self.value += amount


@dataclass
class Gauge:
    value: float = 0.0

    def set(self, value: float) -> None:
        self.value = value


@dataclass
class MetricsSnapshot:
    uptime_seconds: float
    blocks: int
    transactions: int
    peers: int
    mempool: int
    accepted_shares: int
    rejected_shares: int
    finalized_height: int
    last_error: str
    custom: dict[str, float] = field(default_factory=dict)

    def to_json(self) -> dict[str, object]:
        return asdict(self)


class Metrics:
    def __init__(self) -> None:
        self.started_at = time.monotonic()
        self.blocks = Counter()
        self.transactions = Counter()
        self.peers = Gauge()
        self.mempool = Gauge()
        self.accepted_shares = Counter()
        self.rejected_shares = Counter()
        self.finalized_height = Gauge(-1)
        self.last_error = ""
        self.custom: dict[str, float] = {}

    def record_block(self, count: int = 1) -> None:
        self.blocks.inc(count)

    def record_transaction(self, count: int = 1) -> None:
        self.transactions.inc(count)

    def record_share(self, accepted: bool) -> None:
        (self.accepted_shares if accepted else self.rejected_shares).inc()

    def error(self, message: str) -> None:
        self.last_error = message

    def snapshot(self) -> MetricsSnapshot:
        return MetricsSnapshot(
            uptime_seconds=time.monotonic() - self.started_at,
            blocks=self.blocks.value,
            transactions=self.transactions.value,
            peers=int(self.peers.value),
            mempool=int(self.mempool.value),
            accepted_shares=self.accepted_shares.value,
            rejected_shares=self.rejected_shares.value,
            finalized_height=int(self.finalized_height.value),
            last_error=self.last_error,
            custom=dict(self.custom),
        )


class HealthMonitor:
    def __init__(
        self,
        metrics: Metrics,
        max_stale_seconds: float = 600.0,
        max_reject_ratio: float = 0.5,
    ) -> None:
        self.metrics = metrics
        self.max_stale_seconds = max_stale_seconds
        self.max_reject_ratio = max_reject_ratio
        self.last_block_at = time.monotonic()

    def note_block(self) -> None:
        self.last_block_at = time.monotonic()
        self.metrics.record_block()

    def check(self) -> tuple[bool, list[str]]:
        problems: list[str] = []
        snapshot = self.metrics.snapshot()
        if snapshot.last_error:
            problems.append(f"last error: {snapshot.last_error}")
        stale = time.monotonic() - self.last_block_at
        if stale > self.max_stale_seconds:
            problems.append(f"chain stale for {stale:.0f}s")
        total_shares = snapshot.accepted_shares + snapshot.rejected_shares
        if total_shares:
            ratio = snapshot.rejected_shares / total_shares
            if ratio > self.max_reject_ratio:
                problems.append(f"share reject ratio {ratio:.2f}")
        return not problems, problems
