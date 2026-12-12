"""Mining template and block submission helpers shared by RPC and pool services."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from .core.chain import _coinbase, block_subsidy
from .core.config import MAX_SUPPLY
from .core.crypto import merkle_root
from .core.models import Block, BlockHeader
from .core_client import CoreClient


@dataclass(frozen=True)
class BlockTemplate:
    template_id: str
    height: int
    previous_hash: str
    merkle_root: str
    timestamp: int
    difficulty_bits: int
    coinbase_reward: int
    transactions: tuple[Any, ...]
    block: Block

    def to_rpc(self) -> dict[str, Any]:
        header = self.block.header
        return {
            "id": self.template_id,
            "height": self.height,
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root,
            "timestamp": self.timestamp,
            "difficulty_bits": self.difficulty_bits,
            "coinbase_reward": self.coinbase_reward,
            "transactions": [item.txid for item in self.transactions],
            "header": {
                "version": header.version,
                "height": header.height,
                "previous_hash": header.previous_hash,
                "merkle_root": header.merkle_root,
                "timestamp": header.timestamp,
                "difficulty_bits": header.difficulty_bits,
                "nonce": header.nonce,
            },
        }


class TemplateBuilder:
    def __init__(self, client: CoreClient, payout_address: str, fee_bps: int = 0) -> None:
        if not 0 <= fee_bps <= 10_000:
            raise ValueError("fee_bps out of range")
        self.client = client
        self.payout_address = payout_address
        self.fee_bps = fee_bps
        self.current: BlockTemplate | None = None

    def build(self) -> BlockTemplate:
        chain = self.client.chain
        height = chain.height + 1
        reward = min(block_subsidy(height), max(0, MAX_SUPPLY - chain.total_minted))
        fee = reward * self.fee_bps // 10_000
        coinbase = _coinbase(reward - fee, self.payout_address, height)
        transactions = tuple(self.client.mempool.transactions())
        txids = [coinbase.txid, *(tx.txid for tx in transactions)]
        merkle = merkle_root([item.encode() for item in txids]).hex()
        timestamp = chain.tip.header.timestamp + 600
        bits = chain.next_difficulty_bits(timestamp)
        header = BlockHeader(
            version=1,
            height=height,
            previous_hash=chain.tip.hash,
            merkle_root=merkle,
            timestamp=timestamp,
            difficulty_bits=bits,
            nonce=0,
        )
        block = Block(header=header, transactions=(coinbase, *transactions))
        template = BlockTemplate(
            template_id=f"{chain.tip.hash[:16]}-{height}-{int(time.time_ns())}",
            height=height,
            previous_hash=chain.tip.hash,
            merkle_root=merkle,
            timestamp=timestamp,
            difficulty_bits=bits,
            coinbase_reward=reward,
            transactions=transactions,
            block=block,
        )
        self.current = template
        return template

    def submit(self, template_id: str, nonce: int, block_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.current is None or template_id != self.current.template_id:
            return {"accepted": False, "error": "stale template"}
        if not 0 <= nonce < 2**32:
            return {"accepted": False, "error": "nonce out of range"}
        block = self.current.block
        header = block.header
        solved_header = BlockHeader(
            version=header.version,
            height=header.height,
            previous_hash=header.previous_hash,
            merkle_root=header.merkle_root,
            timestamp=header.timestamp,
            difficulty_bits=header.difficulty_bits,
            nonce=nonce,
        )
        solved = Block(header=solved_header, transactions=block.transactions)
        if not self.client.chain.meets_target(solved.hash, solved_header.difficulty_bits):
            return {"accepted": False, "error": "proof of work invalid"}
        return self.client.submit_block(solved)
