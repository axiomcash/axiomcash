"""Stratum-like share protocol MVP for the AxiomCash prototype."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import json
import time

from .core.chain import Blockchain
from .core.config import TARGET_BLOCK_TIME_SECONDS
from .core.models import block_to_json, json_dumps


@dataclass(frozen=True)
class Job:
    job_id: str
    height: int
    previous_hash: str
    merkle_root: str
    timestamp: int
    difficulty_bits: int
    share_bits: int

    def to_message(self) -> dict[str, object]:
        return {"type": "mining.notify", "job": json.loads(json_dumps(self.__dict__))}


@dataclass(frozen=True)
class Share:
    job_id: str
    nonce: int
    worker: str = "default"

    @classmethod
    def from_message(cls, message: dict[str, object]) -> "Share":
        if message.get("type") != "mining.submit":
            raise ValueError("expected mining.submit")
        params = message.get("params")
        if not isinstance(params, dict):
            raise ValueError("missing submit params")
        nonce = int(params["nonce"])
        if nonce < 0 or nonce >= 2**32:
            raise ValueError("nonce out of range")
        return cls(
            job_id=str(params["job_id"]),
            nonce=nonce,
            worker=str(params.get("worker", "default")),
        )


def hash_header(job: Job, nonce: int) -> str:
    payload = json_dumps(
        [
            job.height,
            job.previous_hash,
            job.merkle_root,
            job.timestamp,
            job.difficulty_bits,
            nonce,
        ]
    )
    return hashlib.sha256(payload.encode()).hexdigest()


class MiningPool:
    def __init__(
        self,
        chain: Blockchain,
        payout_address: str,
        fee_bps: int = 100,
        share_bits: int = 8,
    ) -> None:
        if not 0 <= fee_bps <= 10_000:
            raise ValueError("fee_bps out of range")
        self.chain = chain
        self.payout_address = payout_address
        self.fee_bps = fee_bps
        self.share_bits = max(1, min(share_bits, chain.algorithm_bits))
        self.job: Job | None = None
        self.pending_transactions: list[object] = []
        self.pending_coinbase: object | None = None
        self.pending_transactions: list[object] = []
        self.pending_coinbase: object | None = None
        self.accepted = 0
        self.rejected = 0

    def new_job(self, transactions: list[object] | None = None, coinbase: object | None = None) -> Job:
        from .core.crypto import merkle_root
        from .core.models import Transaction

        tx_list = transactions if transactions is not None else list(self.pending_transactions)
        coinbase = coinbase if coinbase is not None else self.pending_coinbase
        if coinbase is None:
            coinbase = Transaction()
        self.pending_transactions = tx_list
        self.pending_coinbase = coinbase
        txids = [coinbase.txid, *(tx.txid for tx in tx_list)]
        merkle = merkle_root([item.encode() for item in txids]).hex()
        timestamp = self.chain.tip.header.timestamp + TARGET_BLOCK_TIME_SECONDS
        self.job = Job(
            job_id=f"{self.chain.height + 1}-{int(time.time_ns())}",
            height=self.chain.height + 1,
            previous_hash=self.chain.tip.hash,
            merkle_root=merkle,
            timestamp=timestamp,
            difficulty_bits=self.chain.next_difficulty_bits(timestamp),
            share_bits=self.share_bits,
        )
        return self.job

    def submit(self, share: Share) -> tuple[bool, str]:
        if self.job is None or share.job_id != self.job.job_id:
            self.rejected += 1
            return False, "stale job"
        if share.nonce < 0 or share.nonce >= 2**32:
            self.rejected += 1
            return False, "nonce out of range"
        digest = hash_header(self.job, share.nonce)
        if not self._meets_share_target(digest):
            self.rejected += 1
            return False, "share below target"
        self.accepted += 1
        return True, digest

    def _meets_share_target(self, digest: str) -> bool:
        prefix_bits = self.share_bits
        full_bytes = prefix_bits // 8
        remainder = prefix_bits % 8
        raw = bytes.fromhex(digest)
        if raw[:full_bytes] != b"\x00" * full_bytes:
            return False
        if remainder == 0:
            return True
        mask = 0xFF << (8 - remainder) & 0xFF
        return raw[full_bytes] & mask == 0

    def coinbase_outputs(self, reward: int) -> list[tuple[str, int]]:
        fee = reward * self.fee_bps // 10_000
        return [(self.payout_address, reward - fee)]


async def serve_pool(pool: MiningPool, host: str = "127.0.0.1", port: int = 0) -> asyncio.AbstractServer:
    async def handler(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            job = pool.job or pool.new_job()
            await _send(writer, {"type": "mining.set_difficulty", "bits": job.share_bits})
            await _send(writer, job.to_message())
            while True:
                message = await _recv(reader)
                share = Share.from_message(message)
                ok, detail = pool.submit(share)
                await _send(
                    writer,
                    {
                        "type": "mining.submit",
                        "result": ok,
                        "detail": detail,
                        "accepted": pool.accepted,
                        "rejected": pool.rejected,
                    },
                )
        except (ValueError, KeyError, asyncio.IncompleteReadError):
            await _send(writer, {"type": "error", "reason": "invalid share"})
        finally:
            writer.close()
            await writer.wait_closed()

    return await asyncio.start_server(handler, host, port)


async def _send(writer: asyncio.StreamWriter, message: dict[str, object]) -> None:
    data = json_dumps(message).encode() + b"\n"
    writer.write(data)
    await writer.drain()


async def _recv(reader: asyncio.StreamReader) -> dict[str, object]:
    line = await reader.readline()
    if not line:
        raise asyncio.IncompleteReadError(b"", 1)
    value = json.loads(line.decode())
    if not isinstance(value, dict):
        raise ValueError("invalid pool message")
    return value
