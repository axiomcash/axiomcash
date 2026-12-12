"""Minimal local P2P protocol with inventory gossip and full synchronization."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any

from .core.chain import Blockchain, ValidationError
from .core.models import (
    block_from_json,
    block_to_json,
    json_dumps,
    _tx_from_json,
    tx_to_json,
)
from .node.mempool import Mempool

MAX_MESSAGE_BYTES = 8_000_000


@dataclass(frozen=True)
class PeerInfo:
    host: str
    port: int

    @property
    def address(self) -> tuple[str, int]:
        return (self.host, self.port)


class P2PNode:
    def __init__(
        self,
        chain: Blockchain,
        mempool: Mempool,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.chain = chain
        self.mempool = mempool
        self.host = host
        self.port = port
        self.peers: set[PeerInfo] = set()
        self.server: asyncio.AbstractServer | None = None

    async def start(self) -> int:
        self.server = await asyncio.start_server(
            self._handle_connection, self.host, self.port
        )
        sockets = self.server.sockets or []
        if sockets:
            self.port = int(sockets[0].getsockname()[1])
        return self.port

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    def add_peer(self, host: str, port: int) -> None:
        self.peers.add(PeerInfo(host, int(port)))

    async def connect(self, peer: PeerInfo) -> None:
        reader, writer = await asyncio.open_connection(peer.host, peer.port)
        try:
            await self._exchange(reader, writer)
        finally:
            writer.close()
            await writer.wait_closed()

    async def sync_from_peers(self) -> None:
        for peer in list(self.peers):
            try:
                reader, writer = await asyncio.open_connection(peer.host, peer.port)
                try:
                    await self._send(writer, {"type": "getblocks", "height": self.chain.height + 1})
                    message = await self._receive(reader)
                    if message.get("type") == "blocks":
                        for payload in message.get("blocks", []):
                            self._accept_block(payload)
                finally:
                    writer.close()
                    await writer.wait_closed()
                return
            except (OSError, ValueError, ValidationError, asyncio.IncompleteReadError):
                continue

    async def broadcast(self, message: dict[str, Any]) -> None:
        for peer in list(self.peers):
            try:
                reader, writer = await asyncio.open_connection(peer.host, peer.port)
                try:
                    await self._send(writer, message)
                    await self._receive(reader)
                finally:
                    writer.close()
                    await writer.wait_closed()
            except (OSError, ValueError, asyncio.IncompleteReadError, KeyError):
                continue

    async def _handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            message = await self._receive(reader)
            reply = self._dispatch(message)
            await self._send(writer, reply)
        except (ValueError, ValidationError, asyncio.IncompleteReadError):
            await self._send(writer, {"type": "error"})
        finally:
            writer.close()
            await writer.wait_closed()

    async def _exchange(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await self._send(writer, {"type": "ping"})
        await self._receive(reader)

    def _dispatch(self, message: dict[str, Any]) -> dict[str, Any]:
        kind = message.get("type")
        if kind == "ping":
            return {"type": "pong", "height": self.chain.height}
        if kind == "getblocks":
            start = int(message.get("height", self.chain.height + 1))
            blocks = [block for block in self.chain.blocks if block.header.height >= start]
            return {
                "type": "blocks",
                "blocks": [block_to_json(block) for block in blocks],
            }
        if kind == "block":
            self._accept_block(message["block"])
            return {"type": "ok", "height": self.chain.height}
        if kind == "tx":
            self._accept_transaction(message["transaction"])
            return {"type": "ok", "height": self.chain.height}
        if kind == "inv":
            return {"type": "ok", "height": self.chain.height}
        return {"type": "error", "reason": "unknown message"}

    def _accept_block(self, payload: dict[str, Any]) -> None:
        block = block_from_json(payload)
        self.chain.apply_block(block)
        self.mempool.revalidate()

    def _accept_transaction(self, payload: dict[str, Any]) -> None:
        self.mempool.add(_tx_from_json(payload))

    async def _send(self, writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
        data = json_dumps(message).encode() + b"\n"
        if len(data) > MAX_MESSAGE_BYTES:
            raise ValueError("p2p message too large")
        writer.write(len(data).to_bytes(4, "big") + data)
        await writer.drain()

    async def _receive(self, reader: asyncio.StreamReader) -> dict[str, Any]:
        raw_length = await reader.readexactly(4)
        length = int.from_bytes(raw_length, "big")
        if length > MAX_MESSAGE_BYTES:
            raise ValueError("p2p message too large")
        payload = await reader.readexactly(length)
        value = json.loads(payload.decode())
        if not isinstance(value, dict):
            raise ValueError("invalid p2p message")
        return value
