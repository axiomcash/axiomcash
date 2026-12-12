"""In-memory transaction pool with consensus-aware validation and eviction."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.chain import Blockchain, ValidationError
from ..core.config import MAX_TRANSACTIONS_PER_BLOCK
from ..core.models import Transaction


@dataclass(frozen=True)
class PoolEntry:
    transaction: Transaction
    fee: int
    weight: int

    @property
    def feerate(self) -> float:
        return self.fee / max(1, self.weight)


class Mempool:
    def __init__(self, chain: Blockchain, max_size: int = MAX_TRANSACTIONS_PER_BLOCK) -> None:
        self.chain = chain
        self.max_size = max_size
        self.entries: dict[str, PoolEntry] = {}

    def add(self, tx: Transaction) -> None:
        if tx.txid in self.entries:
            raise ValidationError("transaction already in mempool")
        if tx.txid in self.chain.spent_txids:
            raise ValidationError("transaction id already spent")
        self.chain.validate_transaction(tx, self.chain.height + 1)
        entry = PoolEntry(
            transaction=tx,
            fee=tx.fee,
            weight=self.chain.tx_weight(tx),
        )
        if len(self.entries) >= self.max_size:
            lowest_txid = min(
                self.entries,
                key=lambda txid: (self.entries[txid].feerate, txid),
            )
            if self.entries[lowest_txid].feerate >= entry.feerate:
                raise ValidationError("mempool full and feerate too low")
            self.entries.pop(lowest_txid)
        self.entries[tx.txid] = entry

    def remove(self, txid: str) -> None:
        self.entries.pop(txid, None)

    def revalidate(self) -> None:
        for txid in list(self.entries):
            try:
                self.chain.validate_transaction(
                    self.entries[txid].transaction, self.chain.height + 1
                )
            except ValidationError:
                self.entries.pop(txid, None)

    def transactions(self, limit: int | None = None) -> list[Transaction]:
        ordered = sorted(
            self.entries.values(),
            key=lambda entry: (-entry.feerate, entry.transaction.txid),
        )
        if limit is not None:
            ordered = ordered[:limit]
        return [entry.transaction for entry in ordered]

    def __len__(self) -> int:
        return len(self.entries)
