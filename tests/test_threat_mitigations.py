from __future__ import annotations

import pytest
import dataclasses

from axiomcash.consensus import ValidatorKey
from axiomcash.contract_security import EconomicPolicy, analyze_contract
from axiomcash.core.chain import Blockchain
from axiomcash.core.crypto import generate_keypair, address_from_public_key
from axiomcash.network import EclipseResistance
from axiomcash.network_defense import RouteDiversityGuard, verify_transport_pin
from axiomcash.p2p_security import PeerManager
from axiomcash.pool_accounting import Payout
from axiomcash.pool_integrity import (
    DisputeEvidence,
    PoolSigner,
    SignedStatement,
    build_payout_proofs,
    payout_root,
    verify_payout_proof,
)
from axiomcash.pow_security import Checkpoint, CheckpointGuard, ReorgMonitor, pq_pow_candidate, quantum_search_speedup
from axiomcash.secure_crypto import key_commitment, secure_compare, wipe_secret_buffer
from axiomcash.stark import (
    create_amount_range_proof,
    fri_soundness_estimate,
    verify_amount_range_proof,
)
from axiomcash.validator_security import DoubleVoteDetector, WeakSubjectivityGuard


def _funded_chain(blocks: int = 1) -> tuple[Blockchain, bytes]:
    chain = Blockchain(difficulty_bits=4)
    key = generate_keypair()
    address = address_from_public_key(key.public_key, key.algorithm_id)
    for _ in range(blocks):
        chain.mine_block(address)
    return chain, address


def test_reorg_monitor_detects_conflicting_tip() -> None:
    chain, address = _funded_chain(2)
    monitor = ReorgMonitor()
    monitor.observe(chain)
    shorter = Blockchain(difficulty_bits=4)
    shorter.blocks = list(chain.blocks)
    block = shorter.blocks[-1]
    header = dataclasses.replace(block.header, nonce=1)
    shorter.blocks[-1] = type(block)(header, tuple())
    shorter.utxos = dict(chain.utxos)
    shorter.nullifiers = set(chain.nullifiers)
    shorter.commitments = set(chain.commitments)
    shorter.spent_txids = set(chain.spent_txids)
    shorter.coinbase_txids = set(chain.coinbase_txids)
    shorter.contracts = dict(chain.contracts)
    shorter.total_minted = chain.total_minted
    shorter.disable_algorithm_ids = set(chain.disabled_algorithm_ids)
    report = monitor.report(shorter)
    assert report.suspect


def test_weak_subjectivity_checkpoint_guard() -> None:
    signer = PoolSigner()
    guard = CheckpointGuard()
    chain, _ = _funded_chain(2)
    checkpoint = Checkpoint(1, chain.blocks[1].hash, "guardian", b"")
    checkpoint = Checkpoint(
        checkpoint.height, checkpoint.block_hash, checkpoint.signer,
        signer.sign(checkpoint.message()),
    )
    assert guard.add(checkpoint, signer.verify)
    assert guard.protects(1, chain.blocks[1].hash)
    assert guard.reject_reorg(chain) is False


def test_quantum_speedup_and_pq_pow_candidate() -> None:
    report = quantum_search_speedup(16)
    assert report["grover_operations"] == 256
    digest_a = pq_pow_candidate(b"challenge", 1, memory_words=32, rounds=2)
    digest_b = pq_pow_candidate(b"challenge", 2, memory_words=32, rounds=2)
    assert len(digest_a) == 32 and digest_a != digest_b


def test_route_diversity_and_transport_pin() -> None:
    manager = PeerManager()
    endpoints = [("203.0.113.10", 8333), ("198.51.100.20", 8333), ("192.0.2.30", 8333)]
    for endpoint in endpoints:
        state = manager.add_peer(*endpoint)
        manager.set_connected(state.endpoint, True)
    guard = RouteDiversityGuard(
        manager,
        asn_map={
            "203.0.113.10": "AS1",
            "198.51.100.20": "AS2",
            "192.0.2.30": "AS3",
        },
    )
    guard.add_anchor(endpoints[0])
    for index, endpoint in enumerate(endpoints):
        guard.add_transport(endpoint, f"peer-{index}", "tcp" if index % 2 == 0 else "tor")
    report = guard.report()
    assert report.healthy
    expected = guard.transports[endpoints[0]]
    assert verify_transport_pin(endpoints[0], expected, expected)
    tampered = type(expected)("peer-x", expected.scheme, expected.transport_fingerprint)
    assert not verify_transport_pin(endpoints[0], expected, tampered)


def test_secure_crypto_helpers() -> None:
    secret = bytearray(b"secret-key")
    commitment = key_commitment(bytes(secret))
    assert secure_compare(commitment, commitment)
    assert not secure_compare(commitment, b"\x00" * len(commitment))
    wipe_secret_buffer(secret)
    assert bytes(secret) == b"\x00" * len(secret)


def test_pool_statement_and_payout_proof() -> None:
    signer = PoolSigner()
    payouts = [Payout("miner-a", 100), Payout("miner-b", 50), Payout("miner-c", 25)]
    root = payout_root(payouts)
    proofs = build_payout_proofs(payouts)
    assert all(verify_payout_proof(root, proof) for proof in proofs)
    statement = SignedStatement(10, 175, 100, root, b"")
    statement = SignedStatement(
        statement.height, statement.reward, statement.total_shares,
        statement.payout_root, signer.sign(statement.message()),
    )
    assert signer.verify(statement.message(), statement.signature)
    dispute = DisputeEvidence(statement, proofs[0], 999, "underpaid")
    assert dispute.verify(signer, root)
    assert not verify_payout_proof(root, type(proofs[0])(proofs[0].worker, 999, proofs[0].index, proofs[0].siblings))


def test_double_vote_detection_and_weak_checkpoint() -> None:
    key = ValidatorKey("validator-1")
       
    detector = DoubleVoteDetector()
    first = key.vote(10, "hash-a")
    second = key.vote(10, "hash-b")
    assert detector.record("validator-1", 10, "hash-a", first.signature) is None
    proof = detector.record("validator-1", 10, "hash-b", second.signature)
    assert proof is not None
    signer = PoolSigner()
    guard = WeakSubjectivityGuard(signer)
    checkpoint = guard.publish(10, "hash-a", 5)
    assert guard.verify(checkpoint)
    assert guard.rejects_chain(8, 10, "hash-a")
    assert guard.rejects_chain(6, 9, "hash-a")


def test_contract_risk_analysis_and_policy() -> None:
    code = bytes.fromhex("60015560006000f3")
    report = analyze_contract(code)
    assert report.storage_writes == 1
    policy = EconomicPolicy(max_risk_score=0)
    assert policy.accepts(code, 1) == (False, "high-risk-contract")
    assert policy.accepts(bytes.fromhex("60006000f3"), 1)[0]


def test_stark_soundness_estimate_and_binding() -> None:
    proof = create_amount_range_proof(12345, 42, query_count=32)
    assert verify_amount_range_proof(proof)
    estimate = fri_soundness_estimate(32, 32)
    assert estimate["estimated_soundness_bits"] >= 0
    proof.fri.roots.reverse()
    assert not verify_amount_range_proof(proof)



def test_core_client_facade_and_js_client_vectors():
    import os
    from pathlib import Path
    import subprocess
    import tempfile

    from axiomcash.core_client import CoreClient

    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        client = CoreClient(os.path.join(tmp, 'client.sqlite3'))
        status = client.status()
        assert status['height'] == 0
        wallet = client.create_wallet(os.path.join(tmp, 'wallet.json'), 'pw')
        assert wallet['address'].startswith('axc1pq')
        client.close()

    interop = root / 'axiomcash/jsclient/vectors/interop-vectors.json'
    consensus = root/'axiomcash/jsclient/vectors/consensus-vectors.json'
    script = root / 'axiomcash/jsclient/bin/axc-client.js'
    assert subprocess.run(['node', str(script), 'verify', str(interop)], cwd=root, capture_output=True).returncode == 0
    assert subprocess.run(['node', str(script), 'verify-consensus', str(consensus)], cwd=root, capture_output=True).returncode == 0



def test_release_gate_vectors_are_reproducible():
    import json
    from pathlib import Path
    import subprocess

    from axiomcash.consensus_vectors import build_block_vectors, verify_block_vectors

    generated = build_block_vectors()
    assert generated == build_block_vectors()
    assert verify_block_vectors(generated) == (True, [])
    root = Path(__file__).resolve().parents[1]
    committed = json.loads((root / 'vectors/consensus-vectors-v2.json').read_text(encoding='utf-8'))
    assert committed == generated
    result = subprocess.run(
        ['python', str(root / 'tools/check_consensus_vectors.py')],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout



def test_desktop_service_wallet_backup_restore_and_send():
    from pathlib import Path
    import tempfile

    from axiomcash.desktop import DesktopConfig, DesktopNode

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        node = DesktopNode(DesktopConfig(root))
        created = node.create_wallet('desktop-password')
        assert created['address'].startswith('axc1pq')
        node.fund_wallet(101)
        assert node.balance() > 0
        destination = root / 'wallet-backup.dat'
        assert node.backup_wallet(destination)['bytes'] > 0
        sent = node.send('axc1pq023cb255d0351af468c7fbad647eb1fa57e86e73f464cf1b46', 0.1)
        assert sent['accepted'] is True
        restored = DesktopNode(DesktopConfig(root / 'restored'))
        assert restored.restore_wallet(destination, 'desktop-password')['address'] == created['address']
        node.close()
        restored.close()



def test_desktop_mempool_mining_and_invalid_recipient():
    from pathlib import Path
    import tempfile

    from axiomcash.core.chain import ValidationError
    from axiomcash.desktop import DesktopConfig, DesktopNode

    with tempfile.TemporaryDirectory() as tmp:
        node = DesktopNode(DesktopConfig(Path(tmp)))
        node.create_wallet('pw')
        node.fund_wallet(101)
        try:
            node.send('not-an-address', 1)
        except ValidationError as exc:
            assert str(exc) == 'recipient address is invalid'
        else:
            raise AssertionError('invalid recipient was accepted')
        sent = node.send('axc1pq023cb255d0351af468c7fbad647eb1fa57e86e73f464cf1b46', 0.1)
        assert sent['accepted'] is True
        assert node.client.status()['mempool'] == 1
        node.mine(1)
        assert node.client.status()['mempool'] == 0
        node.close()



def test_cli_mine_command_persists_blocks():
    from pathlib import Path
    import subprocess
    import sys
    import tempfile

    from axiomcash.wallet import Wallet

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / 'node.sqlite3'
        address = Wallet.generate().address
        result = subprocess.run(
            [sys.executable, '-m', 'axiomcash.cli', 'mine', '--db', str(db), '--address', address, '--blocks', '2'],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert 'mined=2 height=2' in result.stdout
