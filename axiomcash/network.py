"""Public-network NAT traversal and eclipse-resistance helpers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import ipaddress
import random
import socket
import time
from urllib.parse import urlparse

import requests

from .p2p_security import PeerManager


STUN_SERVERS = (
    "stun.l.google.com:19302",
    "stun1.l.google.com:19302",
)


@dataclass(frozen=True)
class Reachability:
    host: str
    port: int
    nat_type: str
    public_endpoint: tuple[str, int] | None

    def to_json(self) -> dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "nat_type": self.nat_type,
            "public_endpoint": self.public_endpoint,
        }


def _resolve_stun(server: str) -> tuple[str, int]:
    host, port = server.rsplit(":", 1)
    return host, int(port)


async def stun_probe(server: str = STUN_SERVERS[0], timeout: float = 2.0) -> tuple[str, int] | None:
    host, port = _resolve_stun(server)
    try:
        loop = asyncio.get_running_loop()
        family, socktype, proto, _, sockaddr = await loop.getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM
        )[0]
        transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, remote_addr=sockaddr
        )
        transport.close()
        return None
    except Exception:
        return None


def public_ip_from_services(urls: tuple[str, ...] = ("https://api.ipify.org", "https://ifconfig.me/ip")) -> str | None:
    for url in urls:
        try:
            response = requests.get(url, timeout=3)
            if response.ok:
                candidate = response.text.strip()
                ipaddress.ip_address(candidate)
                return candidate
        except Exception:
            continue
    return None


def classify_nat(local_ip: str, public_ip: str | None, mapped_port: int | None, listen_port: int) -> Reachability:
    if public_ip is None:
        return Reachability(local_ip, listen_port, "unknown", None)
    if local_ip == public_ip:
        return Reachability(local_ip, listen_port, "public", (public_ip, listen_port))
    if mapped_port == listen_port:
        return Reachability(local_ip, listen_port, "full-cone", (public_ip, mapped_port))
    return Reachability(local_ip, listen_port, "symmetric", (public_ip, mapped_port) if mapped_port else None)


@dataclass
class RelayConfig:
    relays: list[tuple[str, int]] = field(default_factory=list)

    def add_relay(self, host: str, port: int) -> None:
        self.relays.append((host, int(port)))

    def select(self, count: int = 2) -> list[tuple[str, int]]:
        return random.sample(self.relays, min(count, len(self.relays)))


class EclipseResistance:
    def __init__(self, manager: PeerManager, min_groups: int = 3, min_total: int = 3) -> None:
        self.manager = manager
        self.min_groups = min_groups
        self.min_total = min_total

    @staticmethod
    def _group(host: str) -> str:
        address = ipaddress.ip_address(host)
        if address.version == 4:
            return str(ipaddress.IPv4Network(f"{address}/16", strict=False))
        return str(ipaddress.IPv6Network(f"{address}/32", strict=False))

    def is_diverse(self) -> bool:
        connected = [
            peer for peer in self.manager.peers.values()
            if peer.connected and not self.manager.is_banned(peer.endpoint)
        ]
        groups = {self._group(peer.host) for peer in connected}
        return len(connected) >= self.min_total and len(groups) >= self.min_groups

    def recommended_peers(self) -> list[tuple[str, int]]:
        return self.manager.discover()


def parse_peer_uri(uri: str) -> tuple[str, int]:
    parsed = urlparse(uri if "://" in uri else f"axcpeer://{uri}")
    if parsed.hostname is None or parsed.port is None:
        raise ValueError("invalid peer uri")
    return parsed.hostname, parsed.port
