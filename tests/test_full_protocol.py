from __future__ import annotations

import asyncio
import json

import pytest
from cryptography.exceptions import InvalidSignature

from axiomcash.consensus import FinalityGadget, ValidatorKey
from axiomcash.core.models import canonical_json
from axiomcash.core.zk import (
    commitment_for_secret,
    create_spend_proof,
    scalar_from_bytes,
    verify_spend_proof,
)
from axiomcash.interop import build_vectors, check_vectors
from axiomcash.monitoring import HealthMonitor, Metrics
from axiomcash.p2p_security import (
    PeerKey,
    PeerManager,
    RateLimiter,
)
from axiomcash.pool_accounting import RewardSettlement, WorkerRegistry


def test_real_zk_schnorr_proof() -> None:
    secret = scalar_from_bytes(b"test-secret")
    commitment = commitment_for_secret(secret)
    context = canonical_json({"chain_id": "test", "value": 1})
    _, nullifier, proof = create_spend_proof(secret, context)
    assert verify_spend_proof(commitment, nullifier, proof, context)
    assert not verify_spend_proof(commitment, nullifier, proof, b"wrong-context")


def test_bft_finality_certificate() -> None:
    keys = [ValidatorKey(f"validator-{index}") for index in range(4)]
    gadget = FinalityGadget([key.validator() for key in keys])
    for key in keys:
        assert gadget.add_vote(key.vote(10, "block-hash"))
    certificate = gadget.build_certificate(10, "block-hash")
    assert certificate is not None
    assert gadget.verify_certificate(certificate)
    assert gadget.finalized_height() == 10
    assert gadget.quorum == 3


def test_bft_rejects_invalid_signature() -> None:
    keys = [ValidatorKey(f"validator-{index}") for index in range(3)]
    gadget = FinalityGadget([key.validator() for key in keys])
    vote = keys[0].vote(1, "abc")
    bad_vote = vote.__class__(vote.validator, vote.height, vote.block_hash, b"\x00" * 64)
    assert not gadget.add_vote(bad_vote)


def test_peer_identity_and_sybil_controls() -> None:
    key = PeerKey("peer-1")
    identity = key.identity()
    manager = PeerManager(max_per_prefix=1, max_outbound=1)
    state = manager.add_peer("192.168.1.10", 8333, identity)
    manager.set_connected(state.endpoint, True)
    assert state.identity == identity
    with pytest.raises(ValueError):
        manager.add_peer("192.168.1.11", 8333, identity)
    assert not manager.can_connect(("10.0.0.1", 8333), "outbound")
    manager.rate = RateLimiter(2, 60)  # type: ignore[attr-defined]
    limiter = RateLimiter(2, 60)
    assert limiter.allow("peer-1")
    assert limiter.allow("peer-1")
    assert not limiter.allow("peer-1")


def test_pool_accounting_and_settlement() -> None:
    registry = WorkerRegistry()
    keys = [ValidatorKey("worker-1"), ValidatorKey("worker-2")]
    for key in keys:
        registry.register(key.node_id, key)
        assert registry.authenticate(key.node_id, key.public_key)
    registry.record_share("worker-1", True, weight=3)
    registry.record_share("worker-2", True, weight=1)
    settlement = RewardSettlement(registry, method="PPS")
    payouts = settlement.settle(1_000, fee_bps=100)
    assert [payout.amount for payout in payouts] == [742, 247]
    assert all(payout.worker.startswith("worker-") for payout in payouts)


def test_pool_pplns_window() -> None:
    registry = WorkerRegistry()
    key = ValidatorKey("worker-1")
    registry.register(key.node_id, key)
    settlement = RewardSettlement(registry, method="PPLNS")
    settlement.add_share_event("worker-1", 10)
    payouts = settlement.settle(1_000, fee_bps=0)
    assert payouts[0].amount == 1_000


def test_metrics_and_health() -> None:
    metrics = Metrics()
    health = HealthMonitor(metrics, max_stale_seconds=0.01)
    health.note_block()
    metrics.record_share(True)
    metrics.record_share(False)
    assert metrics.snapshot().accepted_shares == 1
    ok, problems = health.check()
    assert ok and not problems
    import time

    time.sleep(0.02)
    ok, problems = health.check()
    assert not ok and any("stale" in item for item in problems)


def test_interop_vectors_roundtrip() -> None:
    vectors = build_vectors()
    report = check_vectors(vectors)
    assert report.supported
    assert not report.mismatches
    tampered = dict(vectors)
    tampered["transaction_id"] = "00" * 32
    assert not check_vectors(tampered).supported
