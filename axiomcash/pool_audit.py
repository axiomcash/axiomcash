"""Tamper-evident audit log and on-chain payout instruction builder."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import time

from .core.chain import Blockchain
from .core.crypto import address_from_public_key, generate_keypair
from .core.models import Transaction, canonical_json
from .pool_accounting import Payout


DOMAIN_AUDIT = b"axiomcash:pool:audit:v1"


@dataclass(frozen=True)
class AuditEvent:
    index: int
    timestamp_ns: int
    kind: str
    payload: dict[str, object]
    previous_hash: str

    def message(self) -> bytes:
        return canonical_json(
            {
                "index": self.index,
                "timestamp_ns": self.timestamp_ns,
                "kind": self.kind,
                "payload": self.payload,
                "previous_hash": self.previous_hash,
            }
        )

    @property
    def event_hash(self) -> str:
        return hashlib.sha256(DOMAIN_AUDIT + self.message()).hexdigest()

    def to_json(self) -> dict[str, object]:
        return {
            "index": self.index,
            "timestamp_ns": self.timestamp_ns,
            "kind": self.kind,
            "payload": self.payload,
            "previous_hash": self.previous_hash,
            "event_hash": self.event_hash,
        }


class AuditLog:
    def __init__(self, secret: bytes) -> None:
        self.secret = secret
        self.events: list[AuditEvent] = []
        self.macs: list[str] = []

    def append(self, kind: str, payload: dict[str, object]) -> AuditEvent:
        previous = self.events[-1].event_hash if self.events else "00" * 32
        event = AuditEvent(
            index=len(self.events),
            timestamp_ns=time.time_ns(),
            kind=kind,
            payload=payload,
            previous_hash=previous,
        )
        self.events.append(event)
        self.macs.append(self.mac(event))
        return event

    def mac(self, event: AuditEvent) -> str:
        return hmac.new(self.secret, event.message(), hashlib.sha256).hexdigest()

    def verify(self) -> bool:
        previous = "00" * 32
        for index, (event, recorded_mac) in enumerate(zip(self.events, self.macs)):
            if event.index != index or event.previous_hash != previous:
                return False
            if not hmac.compare_digest(recorded_mac, self.mac(event)):
                return False
            previous = event.event_hash
        return True

    def export(self) -> str:
        return "\n".join(
            json.dumps({**event.to_json(), "mac": self.mac(event)}, sort_keys=True)
            for event in self.events
        )


@dataclass(frozen=True)
class PayoutInstruction:
    worker: str
    address: str
    amount: int
    txid: str | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "worker": self.worker,
            "address": self.address,
            "amount": self.amount,
            "txid": self.txid,
        }


class OnChainPayouts:
    def __init__(self, chain: Blockchain, operator_keypair) -> None:
        self.chain = chain
        self.operator_keypair = operator_keypair
        self.operator_address = address_from_public_key(
            operator_keypair.public_key, operator_keypair.algorithm_id
        )

    def build(self, payouts: list[Payout], fee: int) -> list[PayoutInstruction]:
        if fee < 0:
            raise ValueError("negative fee")
        instructions: list[PayoutInstruction] = []
        for payout in payouts:
            if payout.amount <= 0:
                continue
            recipient_key = generate_keypair(payout.worker.encode())
            address = address_from_public_key(
                recipient_key.public_key, recipient_key.algorithm_id
            )
            instructions.append(PayoutInstruction(payout.worker, address, payout.amount))
        return instructions

    def verify_outputs(self, instruction: PayoutInstruction) -> bool:
        return any(
            output.address == instruction.address and output.value == instruction.amount
            for block in self.chain.blocks
            for tx in block.transactions
            for output in tx.outputs
        )
