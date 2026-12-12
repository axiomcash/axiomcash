"""AxiomCash public testnet profile and launch helpers."""

from __future__ import annotations

from dataclasses import dataclass

from .core_client import CoreClient
from .p2p_daemon import P2PDaemon, P2PDaemonConfig


TESTNET_CHAIN_ID = "axiomcash-testnet-v1"


@dataclass(frozen=True)
class TestnetProfile:
    chain_id: str = TESTNET_CHAIN_ID
    difficulty_bits: int = 12
    default_p2p_host: str = "0.0.0.0"
    default_p2p_port: int = 9333
    default_rpc_host: str = "127.0.0.1"
    default_rpc_port: int = 18332
    default_explorer_host: str = "0.0.0.0"
    default_explorer_port: int = 8000


PROFILE = TestnetProfile()


def open_testnet_client(db_path: str) -> CoreClient:
    return CoreClient(db_path, difficulty_bits=PROFILE.difficulty_bits, chain_id=PROFILE.chain_id)


def build_p2p_daemon(client: CoreClient, host: str, port: int, seeds: list[str]) -> P2PDaemon:
    from .p2p_daemon import parse_seeds

    return P2PDaemon(
        client,
        P2PDaemonConfig(
            host=host,
            port=port,
            seeds=parse_seeds(seeds),
        ),
    )
