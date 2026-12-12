"""Public-network peer discovery, scoring, Sybil limits, and connection governance."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .core.crypto import hash_256
from .node.mempool import Mempool


@dataclass(frozen=True)
class PeerIdentity:
    node_id: str
    public_key: bytes

    def to_json(self) -> dict[str, str]:
        return {"node_id": self.node_id, "public_key": self.public_key.hex()}


class PeerKey:
    def __init__(self, node_id: str, private_key: Ed25519PrivateKey | None = None) -> None:
        self.node_id = node_id
        self.private_key = private_key or Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    def identity(self) -> PeerIdentity:
        return PeerIdentity(self.node_id, self.public_key)

    def sign(self, payload: bytes) -> bytes:
        return self.private_key.sign(hash_256(b"axiomcash:p2p:identity:v1", payload))

    def private_bytes(self) -> bytes:
        return self.private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )

    @classmethod
    def from_bytes(cls, node_id: str, raw: bytes) -> "PeerKey":
        return cls(node_id, Ed25519PrivateKey.from_private_bytes(raw))


@dataclass
class PeerState:
    host: str
    port: int
    identity: PeerIdentity | None = None
    score: int = 0
    connected: bool = False
    banned_until: float = 0.0
    last_seen: float = field(default_factory=time.time)
    failures: int = 0

    @property
    def endpoint(self) -> tuple[str, int]:
        return (self.host, self.port)


class PeerManager:
    def __init__(
        self,
        max_inbound: int = 8,
        max_outbound: int = 8,
        max_per_prefix: int = 2,
        ban_seconds: float = 300.0,
    ) -> None:
        self.max_inbound = max_inbound
        self.max_outbound = max_outbound
        self.max_per_prefix = max_per_prefix
        self.ban_seconds = ban_seconds
        self.peers: dict[tuple[str, int], PeerState] = {}
        self.identities: dict[str, PeerState] = {}
        self.seed_peers: list[tuple[str, int]] = []

    def add_peer(self, host: str, port: int, identity: PeerIdentity | None = None) -> PeerState:
        endpoint = (host, int(port))
        state = self.peers.get(endpoint) or PeerState(host, int(port))
        state.last_seen = time.time()
        if identity is not None:
            if not self.verify_identity(identity):
                raise ValueError("invalid peer identity")
            existing = self.identities.get(identity.node_id)
            if existing is not None and existing.endpoint != endpoint:
                self.penalize(existing, 20)
                raise ValueError("duplicate peer identity from different endpoint")
            state.identity = identity
            self.identities[identity.node_id] = state
        self.peers[endpoint] = state
        return state

    @staticmethod
    def verify_identity(identity: PeerIdentity, signature: bytes | None = None) -> bool:
        try:
            key = Ed25519PublicKey.from_public_bytes(identity.public_key)
            if signature is not None:
                key.verify(signature, identity.node_id.encode())
            return True
        except Exception:
            return False

    def is_banned(self, endpoint: tuple[str, int]) -> bool:
        state = self.peers.get(endpoint)
        return bool(state and state.banned_until > time.time())

    def can_connect(self, endpoint: tuple[str, int], direction: str) -> bool:
        if self.is_banned(endpoint):
            return False
        state = self.peers.get(endpoint)
        if state and state.identity is None:
            return False
        if direction not in {"inbound", "outbound"}:
            raise ValueError("invalid direction")
        limit = self.max_inbound if direction == "inbound" else self.max_outbound
        active = sum(
            1
            for peer in self.peers.values()
            if peer.connected and peer.identity is not None
        )
        if active >= limit and (state is None or not state.connected):
            return False
        prefix = endpoint[0].rsplit(".", 1)[0]
        same_prefix = sum(
            1
            for peer in self.peers.values()
            if peer.connected and peer.host.rsplit(".", 1)[0] == prefix
        )
        return same_prefix < self.max_per_prefix or bool(state and state.connected)

    def set_connected(self, endpoint: tuple[str, int], connected: bool) -> None:
        state = self.peers.get(endpoint)
        if state is not None:
            state.connected = connected
            state.last_seen = time.time()

    def reward(self, endpoint: tuple[str, int], amount: int = 1) -> None:
        state = self.peers.get(endpoint)
        if state is not None:
            state.score += amount
            state.failures = 0

    def penalize(self, state: PeerState, amount: int = 10) -> None:
        state.score -= amount
        state.failures += 1
        if state.score < -50 or state.failures >= 5:
            state.banned_until = time.time() + self.ban_seconds

    def add_seed(self, host: str, port: int) -> None:
        endpoint = (host, int(port))
        if endpoint not in self.seed_peers:
            self.seed_peers.append(endpoint)

    def discover(self) -> list[tuple[str, int]]:
        return list(self.seed_peers)

    def remove_stale(self, max_age: float = 3600.0) -> None:
        now = time.time()
        stale = [
            endpoint
            for endpoint, state in self.peers.items()
            if not state.connected and now - state.last_seen > max_age
        ]
        for endpoint in stale:
            state = self.peers.pop(endpoint, None)
            if state and state.identity:
                self.identities.pop(state.identity.node_id, None)


class RateLimiter:
    def __init__(self, capacity: int, refill_seconds: float) -> None:
        self.capacity = capacity
        self.refill_seconds = refill_seconds
        self.tokens: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        tokens, updated = self.tokens.get(key, (float(self.capacity), now))
        elapsed = max(0.0, now - updated)
        tokens = min(float(self.capacity), tokens + elapsed * self.capacity / self.refill_seconds)
        if tokens < 1:
            self.tokens[key] = (tokens, now)
            return False
        self.tokens[key] = (tokens - 1, now)
        return True


class PeerTransport:
    def __init__(
        self,
        chain: object,
        mempool: Mempool,
        manager: PeerManager,
        limiter: RateLimiter | None = None,
    ) -> None:
        self.chain = chain
        self.mempool = mempool
        self.manager = manager
        self.limiter = limiter or RateLimiter(120, 60)
        self.server: asyncio.AbstractServer | None = None
        self.connections: set[asyncio.StreamWriter] = set()

    async def start(self, host: str, port: int = 0) -> int:
        self.server = await asyncio.start_server(self._handle, host, port)
        sockets = self.server.sockets or []
        return int(sockets[0].getsockname()[1]) if sockets else port

    async def stop(self) -> None:
        for writer in list(self.connections):
            writer.close()
            await writer.wait_closed()
        self.connections.clear()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    def _rate_allowed(self, endpoint: tuple[str, int]) -> bool:
        return self.limiter.allow(f"{endpoint[0]}:{endpoint[1]}")

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")
        endpoint = (str(peer[0]), int(peer[1]))
        state = self.manager.peers.get(endpoint)
        if state is None or not self.manager.can_connect(endpoint, "inbound"):
            writer.close()
            await writer.wait_closed()
            return
        self.connections.add(writer)
        self.manager.set_connected(endpoint, True)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                if not self._rate_allowed(endpoint):
                    self.manager.penalize(state, 5)
                    break
                import json
                from .p2p import P2PNode

                message = json.loads(line.decode())
                node = P2PNode(self.chain, self.mempool)
                result = node._dispatch(message)
                self.manager.reward(endpoint)
                writer.write((json.dumps(result, sort_keys=True) + "\n").encode())
                await writer.drain()
        except Exception:
            self.manager.penalize(state)
        finally:
            self.manager.set_connected(endpoint, False)
            self.connections.discard(writer)
            writer.close()
            await writer.wait_closed()
