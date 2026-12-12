"""Route diversity, peer transport pinning, and eclipse attack detection."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from .core.crypto import hash_256
from .network import EclipseResistance
from .p2p_security import PeerManager, PeerState


@dataclass(frozen=True)
class PeerTransport:
    peer_id: str
    scheme: str
    transport_fingerprint: bytes

    def to_json(self) -> dict[str, str]:
        return {
            "peer_id": self.peer_id,
            "scheme": self.scheme,
            "transport_fingerprint": self.transport_fingerprint.hex(),
        }


@dataclass
class RouteDiversityReport:
    peers: int
    address_groups: int
    asn_groups: int
    transport_groups: int
    healthy: bool

    def to_json(self) -> dict[str, object]:
        return {
            "peers": self.peers,
            "address_groups": self.address_groups,
            "asn_groups": self.asn_groups,
            "transport_groups": self.transport_groups,
            "healthy": self.healthy,
        }


class RouteDiversityGuard:
    def __init__(
        self,
        manager: PeerManager,
        min_asn_groups: int = 3,
        min_transport_groups: int = 2,
        asn_map: dict[str, str] | None = None,
    ) -> None:
        self.manager = manager
        self.min_asn_groups = min_asn_groups
        self.min_transport_groups = min_transport_groups
        self.asn_map = asn_map or {}
        self.transports: dict[tuple[str, int], PeerTransport] = {}
        self.anchor_peers: set[tuple[str, int]] = set()

    def add_transport(
        self,
        endpoint: tuple[str, int],
        peer_id: str,
        scheme: str,
        certificate_fingerprint: bytes | None = None,
    ) -> PeerTransport:
        fingerprint = certificate_fingerprint or hash_256(peer_id, scheme)[:16]
        transport = PeerTransport(peer_id, scheme, fingerprint)
        self.transports[endpoint] = transport
        return transport

    def add_anchor(self, endpoint: tuple[str, int]) -> None:
        self.anchor_peers.add(endpoint)

    def _asn(self, host: str) -> str:
        if host in self.asn_map:
            return self.asn_map[host]
        try:
            address = ipaddress.ip_address(host)
            prefix = str(address).rsplit(".", 1)[0] if address.version == 4 else ":".join(str(address).split(":")[:2])
            return f"prefix:{prefix}"
        except ValueError:
            return f"host:{host}"

    def report(self) -> RouteDiversityReport:
        connected: list[PeerState] = [
            peer for peer in self.manager.peers.values()
            if peer.connected and not self.manager.is_banned(peer.endpoint)
        ]
        address_groups = {EclipseResistance._group(peer.host) for peer in connected}
        asn_groups = {self._asn(peer.host) for peer in connected}
        transport_groups = {
            self.transports[peer.endpoint].scheme
            for peer in connected
            if peer.endpoint in self.transports
        }
        anchors_present = len(self.anchor_peers & {peer.endpoint for peer in connected}) > 0
        healthy = (
            len(connected) >= 3
            and len(address_groups) >= 2
            and len(asn_groups) >= self.min_asn_groups
            and len(transport_groups) >= self.min_transport_groups
            and anchors_present
        )
        return RouteDiversityReport(
            peers=len(connected),
            address_groups=len(address_groups),
            asn_groups=len(asn_groups),
            transport_groups=len(transport_groups),
            healthy=healthy,
        )


def verify_transport_pin(
    endpoint: tuple[str, int],
    expected: PeerTransport,
    observed: PeerTransport,
) -> bool:
    return (
        endpoint is not None
        and expected.peer_id == observed.peer_id
        and expected.scheme == observed.scheme
        and hmac_compare(expected.transport_fingerprint, observed.transport_fingerprint)
    )


def hmac_compare(left: bytes, right: bytes) -> bool:
    import hmac

    return hmac.compare_digest(left, right)
