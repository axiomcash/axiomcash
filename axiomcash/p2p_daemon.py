"""Deployable P2P daemon loop for public testnet nodes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import time

from .core_client import CoreClient
from .p2p import P2PNode, PeerInfo


@dataclass
class P2PDaemonConfig:
    host: str = "0.0.0.0"
    port: int = 9333
    seeds: list[PeerInfo] = field(default_factory=list)
    sync_interval_seconds: int = 30
    reconnect_interval_seconds: int = 15


class P2PDaemon:
    def __init__(self, client: CoreClient, config: P2PDaemonConfig) -> None:
        self.client = client
        self.config = config
        self.node = P2PNode(client.chain, client.mempool, host=config.host, port=config.port)
        self._running = False

    async def start(self) -> int:
        port = await self.node.start()
        self._running = True
        for seed in self.config.seeds:
            self.node.add_peer(seed.host, seed.port)
        asyncio.create_task(self._sync_loop())
        return port

    async def stop(self) -> None:
        self._running = False
        await self.node.stop()

    async def _sync_loop(self) -> None:
        while self._running:
            await self.node.sync_from_peers()
            await asyncio.sleep(self.config.sync_interval_seconds)

    async def run_forever(self) -> None:
        await self.start()
        try:
            while self._running:
                await asyncio.sleep(1)
        finally:
            await self.stop()


def parse_seeds(values: list[str]) -> list[PeerInfo]:
    seeds: list[PeerInfo] = []
    for value in values:
        host, _, port = value.rpartition(":")
        if not host or not port.isdigit():
            raise ValueError(f"invalid seed: {value}")
        seeds.append(PeerInfo(host, int(port)))
    return seeds
