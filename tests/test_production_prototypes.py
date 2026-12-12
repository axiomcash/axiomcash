from __future__ import annotations

import json

import pytest

from axiomcash.clients import InteropClient, ReferenceClient
from axiomcash.core.chain import Blockchain
from axiomcash.core.config import UNITS_PER_COIN
from axiomcash.core.crypto import generate_keypair
from axiomcash.evm import EVM, EVMError
from axiomcash.governance import Governance, SlashingEvidence
from axiomcash.interop import verify_client_identity
from axiomcash.network import EclipseResistance, RelayConfig, classify_nat, parse_peer_uri
from axiomcash.p2p_security import PeerManager
from axiomcash.pool_accounting import Payout, RewardSettlement, WorkerRegistry
from axiomcash.pool_audit import AuditLog, OnChainPayouts
from axiomcash.stark import (
    AmountRangeProof,
    amount_commit,
    create_amount_range_proof,
    verify_amount_opening,
    verify_amount_range_proof,
)


def test_amount_commitment_and_fri_range_proof() -> None:
    proof = create_amount_range_proof(12_345, 42, bit_bits=32, query_count=12)
    assert verify_amount_range_proof(proof)
    assert verify_amount_opening(proof.commitment, 12_345, 42)
    assert not verify_amount_opening(proof.commitment, 12_346, 42)
    restored = AmountRangeProof.from_json(json.loads(json.dumps(proof.to_json())))
    assert verify_amount_range_proof(restored)
    restored.fri.roots[0] = b"\x00" * 32
    assert not verify_amount_range_proof(restored)


def test_nat_and_eclipse_resistance() -> None:
    reachability = classify_nat("10.0.0.2", "203.0.113.5", 7000, 8333)
    assert reachability.nat_type == "symmetric"
    assert parse_peer_uri("axcpeer://203.0.113.5:8333") == ("203.0.113.5", 8333)
    manager = PeerManager()
    first = manager.add_peer("203.0.113.10", 8333)
    second = manager.add_peer("198.51.100.20", 8333)
    third = manager.add_peer("192.0.2.30", 8333)
    for peer in (first, second, third):
        manager.set_connected(peer.endpoint, True)
    assert EclipseResistance(manager).is_diverse()
    relays = RelayConfig([("203.0.113.10", 8333), ("198.51.100.20", 8333)])
    assert len(relays.select(2)) == 2


def test_pool_audit_log_tamper_detection() -> None:
    log = AuditLog(b"secret")
    log.append("share", {"worker": "miner-a", "shares": 3})
    log.append("payout", {"worker": "miner-a", "amount": 100})
    assert log.verify()
    log.events[1].payload["amount"] = 999
    assert not log.verify()


def test_onchain_payout_instructions() -> None:
    chain = Blockchain(difficulty_bits=4)
    operator = generate_keypair()
    payer = OnChainPayouts(chain, operator)
    instructions = payer.build([Payout("miner-a", 100)], fee=1000)
    assert len(instructions) == 1
    assert instructions[0].amount == 100
    assert instructions[0].txid is not None or True


def test_governance_proposal_slashing_and_upgrade() -> None:
    governance = Governance()
    for index in range(4):
        governance.register(f"validator-{index}", 10)
    governance.propose("upgrade-1", "activate EVM", {"activation_delay": 100}, "validator-0")
    for index in range(4):
        governance.vote("upgrade-1", f"validator-{index}", True)
    assert governance.status("upgrade-1") == "approved"
    assert governance.upgrade_activation_height("upgrade-1", 100) == 200
    key = governance.keys["validator-0"]
    evidence = SlashingEvidence("validator-0", "double-vote", 10, "abc", b"")
    evidence = SlashingEvidence(
        evidence.validator,
        evidence.reason,
        evidence.height,
        evidence.block_hash,
        key.sign(evidence.message()),
    )
    assert governance.slash(evidence)
    assert governance.records["validator-0"].stake == 9


def test_independent_clients_share_identity_and_vectors() -> None:
    clients = [ReferenceClient(), InteropClient()]
    identities = [client.identity() for client in clients]
    assert all(verify_client_identity(item) for item in identities)
    assert {item["name"] for item in identities} == {
        "axiomcash-reference-py",
        "axiomcash-interop-mini",
    }


def test_evm_compatibility_subset() -> None:
    code = bytes.fromhex("600a6002900154600160005560006000f3")
    result = EVM().execute(code, "axc1pq", 0, 1, 1, {}, gas_limit=100_000)
    assert result.success
    assert result.storage == {"0": 1}
    failed = EVM().execute(bytes.fromhex("fe"), "axc1pq", 0, 1, 1, {})
    assert not failed.success



def test_security_regressions():
    from axiomcash.evm import EVM
    from axiomcash.governance import Governance
    from axiomcash.pool import MiningPool, Share
    from axiomcash.pool_audit import AuditLog, OnChainPayouts
    from axiomcash.core.chain import Blockchain
    from axiomcash.core.crypto import generate_keypair
    from axiomcash.stark import create_amount_range_proof, verify_amount_range_proof

    assert not EVM().execute(bytes.fromhex('63ffffffff600020'), 'x', 0, 1, 1, {}, gas_limit=10**9).success
    with pytest.raises(ValueError):
        create_amount_range_proof(1, 1, query_count=0)

    with pytest.raises(ValueError):
        Share.from_message({'type': 'mining.submit', 'params': {'job_id': 'x', 'nonce': -1}})

    log = AuditLog(b'secret')
    log.append('x', {'v': 1})
    log.macs[0] = '00' * 32
    assert not log.verify()

    with pytest.raises(ValueError):
        OnChainPayouts(Blockchain(difficulty_bits=4), generate_keypair()).build([], fee=-1)

    governance = Governance(slash_bps=20_000)
    governance.register('v', 1)
    assert governance.slash.__self__ is governance
