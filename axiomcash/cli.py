"""Command line demonstration and prototype node commands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .core.chain import Blockchain
from .core.config import UNITS_PER_COIN
from .core.crypto import address_from_public_key, generate_keypair
from .core.models import Block, ContractCall, ContractState, ShieldedSpend, SpendProof, json_dumps
from .core_client import CoreClient
from .explorer import serve
from .node import BlockStore, Mempool
from .p2p import P2PNode
from .pool import MiningPool, Share, hash_header, serve_pool
from .consensus import FinalityGadget, ValidatorKey
from .p2p_security import PeerKey, PeerManager
from .pool_accounting import RewardSettlement, WorkerRegistry
from .monitoring import HealthMonitor, Metrics
from .interop import build_vectors, check_vectors, save_vectors
from .stark import create_amount_range_proof, fri_soundness_estimate, verify_amount_range_proof
from .network import EclipseResistance, RelayConfig, classify_nat, parse_peer_uri
from .pool_audit import AuditLog
from .governance import Governance
from .evm import EVM
from .interop import verify_client_identity
from .clients import ReferenceClient, InteropClient
from .pow_security import CheckpointGuard, ReorgMonitor, quantum_search_speedup, pq_pow_candidate
from .network_defense import RouteDiversityGuard, verify_transport_pin
from .secure_crypto import key_commitment, secure_compare, wipe_secret_buffer
from .pool_integrity import PoolSigner, Payout, build_payout_proofs, payout_root, verify_payout_proof, SignedStatement, DisputeEvidence
from .validator_security import DoubleVoteDetector, WeakSubjectivityGuard
from .contract_security import EconomicPolicy, analyze_contract
from .consensus_harness import run_consensus_vectors, compare_client_results
from .wallet import Wallet


def _mine(chain: Blockchain, miner_address: str, blocks: int) -> None:
    for _ in range(blocks):
        chain.mine_block(miner_address)


def _load_chain(db_path: str, difficulty_bits: int = 4) -> tuple[Blockchain, BlockStore]:
    chain = Blockchain(difficulty_bits=difficulty_bits)
    store = BlockStore(db_path)
    if store.load_chain(chain):
        return chain, store
    store.connection.execute("DELETE FROM blocks")
    store.connection.execute("DELETE FROM transactions")
    store.connection.execute("DELETE FROM state")
    store.connection.commit()
    store.save_block(chain.tip, 0)
    store.save_state(chain)
    return chain, store


def demo() -> None:
    chain = Blockchain(difficulty_bits=4)
    miner_key = generate_keypair(b"miner")
    alice_key = generate_keypair(b"alice")
    bob_key = generate_keypair(b"bob")
    miner_address = address_from_public_key(miner_key.public_key, miner_key.algorithm_id)
    alice_address = address_from_public_key(alice_key.public_key, alice_key.algorithm_id)
    bob_address = address_from_public_key(bob_key.public_key, bob_key.algorithm_id)

    print("AxiomCash prototype demo")
    print(f"miner: {miner_address}")
    print(f"alice: {alice_address}")
    print(f"bob:   {bob_address}")

    _mine(chain, miner_address, 201)
    print(f"height={chain.height} supply={chain.total_supply() / UNITS_PER_COIN:.0f} AXC")

    reward_tx = chain.build_transaction(miner_key, [(alice_address, 100 * UNITS_PER_COIN)], fee=1000)
    chain.mine_block(miner_address, [reward_tx])
    _mine(chain, miner_address, 100)
    print(f"after transfer: alice={chain.balance(alice_address) / UNITS_PER_COIN:.0f} AXC")

    payment = chain.build_transaction(alice_key, [(bob_address, 10 * UNITS_PER_COIN)], fee=1000)
    chain.mine_block(miner_address, [payment])
    _mine(chain, miner_address, 100)
    print(f"after payment: bob={chain.balance(bob_address) / UNITS_PER_COIN:.0f} AXC")

    chain.contracts["counter"] = ContractState(
        code=bytes([0x01, 0x00, 0x00, 0x00, 0x07, 0x01, 0x00, 0x00, 0x00, 0x05, 0x02])
    )
    call = ContractCall(contract="counter", method="increment", gas_limit=100_000)
    contract_tx = chain.build_transaction(bob_key, [], fee=1000, contract_call=call)
    chain.mine_block(miner_address, [contract_tx])
    print(f"contract result={chain.contracts['counter'].storage.get('increment')}")

    commitment = b"\x11" * 32
    chain.commitments.add(commitment)
    proof = SpendProof.create(b"spending-key", commitment)
    shielded_tx = chain.build_transaction(
        miner_key,
        [],
        shielded_spends=(
            ShieldedSpend(
                commitment,
                proof.nullifier,
                proof.proof,
                value=5 * UNITS_PER_COIN + 101,
            ),
        ),
        fee=1000,
        allow_negative_change=True,
    )
    chain.mine_block(miner_address, [shielded_tx])
    print(f"shielded commitments={len(chain.commitments)} nullifiers={len(chain.nullifiers)}")
    print(f"final height={chain.height} total minted={chain.total_minted / UNITS_PER_COIN:.0f} AXC")


def node_demo(db_path: str) -> None:
    fresh = not Path(db_path).exists()
    chain, store = _load_chain(db_path)
    miner = Wallet.generate()
    print(f"node database: {db_path}")
    print(f"height={chain.height} miner={miner.address}")

    if fresh:
        for _ in range(301):
            block, _ = chain.mine_block(miner.address)
            store.save_block(block, chain.height)

    alice = Wallet.generate()
    funding = chain.build_transaction(
        miner.keypair, [(alice.address, 50 * UNITS_PER_COIN)], fee=1000
    )
    pool = Mempool(chain)
    pool.add(funding)
    block, _ = chain.mine_block(miner.address, pool.transactions())
    pool.revalidate()
    store.save_block(block, chain.height)
    store.save_state(chain)
    print(f"height={chain.height} alice_balance={alice.balance(chain) / UNITS_PER_COIN:.0f} AXC")
    print(f"mempool={len(pool)} blocks_in_db={store.height + 1}")
    store.close()


def _chain_with_funds_for_cli() -> tuple[Blockchain, object, str]:
    chain = Blockchain(difficulty_bits=4)
    miner = generate_keypair()
    miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
    for _ in range(201):
        chain.mine_block(miner_address)
    return chain, miner, miner_address


def p2p_demo() -> None:
    import asyncio

    async def run() -> None:
        source = Blockchain(difficulty_bits=4)
        target = Blockchain(difficulty_bits=4)
        miner = Wallet.generate()
        source_node = P2PNode(source, Mempool(source))
        target_node = P2PNode(target, Mempool(target))
        source_port = await source_node.start()
        await target_node.start()
        target_node.add_peer("127.0.0.1", source_port)
        for _ in range(5):
            source.mine_block(miner.address)
        await target_node.sync_from_peers()
        print(f"source_height={source.height} target_height={target.height}")
        print(f"state_match={source.state_root() == target.state_root()}")
        await source_node.stop()
        await target_node.stop()

    asyncio.run(run())


def pool_demo() -> None:
    import asyncio

    async def run() -> None:
        from .pool import Job

        chain, _, miner_address = _chain_with_funds_for_cli()
        pool = MiningPool(chain, miner_address, share_bits=10)
        server = await serve_pool(pool, host="127.0.0.1", port=0)
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        job = None
        while True:
            message = json.loads((await reader.readline()).decode())
            if message.get("type") == "mining.notify":
                job = Job(**message["job"])
                break
        assert job is not None
        nonce = 0
        while not pool._meets_share_target(hash_header(job, nonce)):
            nonce += 1
        submit = json_dumps(
            {
                "type": "mining.submit",
                "params": {"job_id": job.job_id, "nonce": nonce, "worker": "demo"},
            }
        ) + "\n"
        writer.write(submit.encode())
        await writer.drain()
        response = json.loads((await reader.readline()).decode())
        print(json_dumps(response))
        writer.close()
        await writer.wait_closed()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def finality_demo() -> None:
    keys = [ValidatorKey(f"validator-{index}") for index in range(4)]
    gadget = FinalityGadget([key.validator() for key in keys])
    for key in keys:
        gadget.add_vote(key.vote(100, "block-finality-demo"))
    certificate = gadget.build_certificate(100, "block-finality-demo")
    print(json_dumps(certificate.to_json() if certificate else {"finalized": False}))


def pool_settlement_demo() -> None:
    registry = WorkerRegistry()
    for name in ("miner-a", "miner-b"):
        key = ValidatorKey(name)
        registry.register(name, key)
        registry.record_share(name, True, weight=3 if name == "miner-a" else 1)
    settlement = RewardSettlement(registry, method="PPS")
    payouts = settlement.settle(1_000 * UNITS_PER_COIN, fee_bps=100)
    print(json_dumps([payout.to_json() for payout in payouts]))


def interop_demo(path: str) -> None:
    destination = save_vectors(path)
    report = check_vectors(build_vectors())
    print(json_dumps({"path": str(destination), **report.to_json()}))


def monitoring_demo() -> None:
    metrics = Metrics()
    health = HealthMonitor(metrics)
    health.note_block()
    metrics.record_share(True)
    metrics.record_transaction(2)
    healthy, problems = health.check()
    print(json_dumps({"healthy": healthy, "problems": problems, **metrics.snapshot().to_json()}))


def p2p_security_demo() -> None:
    key = PeerKey("peer-alpha")
    identity = key.identity()
    manager = PeerManager(max_outbound=8, max_inbound=8, max_per_prefix=2)
    state = manager.add_peer("203.0.113.10", 8333, identity)
    manager.set_connected(state.endpoint, True)
    print(
        json_dumps(
            {
                "identity": identity.to_json(),
                "can_connect": manager.can_connect(("203.0.113.11", 8333), "outbound"),
                "seeds": manager.discover(),
            }
        )
    )


def stark_demo() -> None:
    proof = create_amount_range_proof(12_345, 42)
    print(
        json_dumps(
            {
                "valid": verify_amount_range_proof(proof),
                "commitment": proof.commitment.hex(),
                "queries": proof.query_count,
            }
        )
    )


def nat_demo() -> None:
    from .p2p_security import PeerManager

    manager = PeerManager()
    manager.add_seed("203.0.113.10", 8333)
    manager.add_seed("198.51.100.20", 8333)
    resistance = EclipseResistance(manager)
    reachability = classify_nat("10.0.0.2", "203.0.113.5", 7000, 8333)
    print(
        json_dumps(
            {
                "reachability": reachability.to_json(),
                "diverse": resistance.is_diverse(),
                "recommended": resistance.recommended_peers(),
                "parsed": parse_peer_uri("axcpeer://203.0.113.10:8333"),
            }
        )
    )


def audit_demo() -> None:
    log = AuditLog(b"demo-audit-secret")
    log.append("share", {"worker": "miner-a", "difficulty": 10})
    log.append("payout", {"worker": "miner-a", "amount": 1000})
    print(json_dumps({"valid": log.verify(), "events": len(log.events), "log": log.export()}))


def governance_demo() -> None:
    governance = Governance()
    for index in range(4):
        governance.register(f"validator-{index}", 10)
    governance.propose("upgrade-1", "EVM activation", {"activation_delay": 2016}, "validator-0")
    for index in range(4):
        governance.vote("upgrade-1", f"validator-{index}", True)
    print(
        json_dumps(
            {
                "status": governance.status("upgrade-1"),
                "activation_height": governance.upgrade_activation_height("upgrade-1", 100),
            }
        )
    )


def multiclient_demo() -> None:
    clients = [ReferenceClient(), InteropClient()]
    identities = [client.identity() for client in clients]
    print(json_dumps({"clients": identities, "valid": all(verify_client_identity(item) for item in identities)}))


def evm_demo() -> None:
    result = EVM().execute(
        bytes.fromhex("600a6002900154600160005560006000f3"),
        "axc1pq-demo",
        0,
        1,
        1,
        {},
    )
    print(json_dumps(result.to_json()))


def threat_demo() -> None:
    from dataclasses import replace

    chain = Blockchain(difficulty_bits=4)
    key = generate_keypair()
    address = address_from_public_key(key.public_key, key.algorithm_id)
    chain.mine_block(address)

    monitor = ReorgMonitor()
    monitor.observe(chain)
    reorg = monitor.report(chain)
    checkpoint_guard = CheckpointGuard()
    quantum = quantum_search_speedup(32)
    pow_digest = pq_pow_candidate(b"challenge", 7, memory_words=16, rounds=2)

    signer = PoolSigner()
    payouts = [Payout("miner-a", 600), Payout("miner-b", 400)]
    root = payout_root(payouts)
    statement = SignedStatement(chain.height, 1000, 10, root, b"")
    statement = replace(statement, signature=signer.sign(statement.message()))
    proofs = build_payout_proofs(payouts)
    validator = ValidatorKey("validator-1")
    detector = DoubleVoteDetector()
    detector.record(validator.node_id, 1, "hash-a", validator.vote(1, "hash-a").signature)
    equivocation = detector.record(
        validator.node_id, 1, "hash-b", validator.vote(1, "hash-b").signature
    )
    weak_guard = WeakSubjectivityGuard(signer)
    checkpoint = weak_guard.publish(1, "hash-a", 1)
    policy = EconomicPolicy()
    accepted, reason = policy.accepts(bytes.fromhex("60006000f3"), 1)
    proof = create_amount_range_proof(999, 1)
    vectors = run_consensus_vectors()
    left, right = vectors, [dict(item) for item in vectors]
    consistent, mismatches = compare_client_results(left, right)
    secret = bytearray(b"secret")
    commitment = key_commitment(bytes(secret))
    wipe_secret_buffer(secret)

    print(
        json_dumps(
            {
                "reorg": reorg.to_json(),
                "checkpoint_protected": checkpoint_guard.protects(
                    chain.height, chain.tip.hash
                ),
                "quantum": quantum,
                "pq_pow": pow_digest.hex(),
                "pool_statement_valid": signer.verify(
                    statement.message(), statement.signature
                ),
                "payout_proofs_valid": all(
                    verify_payout_proof(root, item) for item in proofs
                ),
                "equivocation_detected": equivocation is not None,
                "weak_checkpoint_valid": weak_guard.verify(checkpoint),
                "contract_policy": reason if not accepted else "ok",
                "contract_risk": analyze_contract(bytes.fromhex("600155f3")).to_json(),
                "stark_soundness": fri_soundness_estimate(32, 32),
                "stark_valid": verify_amount_range_proof(proof),
                "clients_consistent": consistent,
                "client_mismatches": mismatches,
                "secret_wiped": bytes(secret) == b"\x00" * len(secret),
                "commitment": commitment.hex(),
                "secure_compare": secure_compare(commitment, commitment),
            }
        )
    )


def wallet_create(path: str, password: str) -> None:
    wallet = Wallet.generate()
    wallet.save(path, password)
    print(json_dumps(wallet.describe()))


def wallet_show(path: str, password: str) -> None:
    print(json_dumps(Wallet.load(path, password).describe()))


def explorer_serve(db_path: str, host: str, port: int) -> None:
    chain, store = _load_chain(db_path)
    metrics = Metrics()
    health = HealthMonitor(metrics)
    metrics.blocks.set(chain.height)
    health.last_block_at = __import__("time").monotonic()
    server = serve(chain, store, host=host, port=port, metrics=metrics, health=health)
    print(f"AxiomCash explorer at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="axiomcash")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("demo", help="run a local demonstration")
    subparsers.add_parser("p2p-demo", help="sync two local P2P nodes")
    subparsers.add_parser("pool-demo", help="run a Stratum-like share demo")
    subparsers.add_parser("finality-demo", help="run a BFT finality demo")
    subparsers.add_parser("settlement-demo", help="run a pool settlement demo")
    subparsers.add_parser("monitor-demo", help="show monitoring snapshot")
    subparsers.add_parser("p2p-security-demo", help="show peer governance identity")
    interop_parser = subparsers.add_parser("interop-demo", help="write and verify golden vectors")
    interop_parser.add_argument("--path", default="interop-vectors.json")
    subparsers.add_parser("threat-demo", help="show threat mitigation prototypes")
    subparsers.add_parser("stark-demo", help="run amount-hiding proof demo")
    subparsers.add_parser("nat-demo", help="show NAT and eclipse defenses")
    subparsers.add_parser("audit-demo", help="show pool audit log")
    subparsers.add_parser("governance-demo", help="show validator governance")
    subparsers.add_parser("multiclient-demo", help="show independent clients")
    subparsers.add_parser("evm-demo", help="run EVM compatibility demo")

    mine_parser = subparsers.add_parser("mine", help="mine blocks into a persistent node database")
    mine_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")
    mine_parser.add_argument("--address", required=True)
    mine_parser.add_argument("--blocks", type=int, default=1)

    rpc_parser = subparsers.add_parser("rpc-server", help="run JSON-RPC server")
    rpc_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")
    rpc_parser.add_argument("--address", required=True)
    rpc_parser.add_argument("--host", default="127.0.0.1")
    rpc_parser.add_argument("--port", type=int, default=8332)
    rpc_parser.add_argument("--token", default="")

    stratum_parser = subparsers.add_parser("stratum-server", help="run Stratum mining service")
    stratum_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")
    stratum_parser.add_argument("--address", required=True)
    stratum_parser.add_argument("--host", default="0.0.0.0")
    stratum_parser.add_argument("--port", type=int, default=3333)
    stratum_parser.add_argument("--password", default="")

    p2p_parser = subparsers.add_parser("p2p-server", help="run deployable P2P node")
    p2p_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")
    p2p_parser.add_argument("--host", default="0.0.0.0")
    p2p_parser.add_argument("--port", type=int, default=9333)
    p2p_parser.add_argument("--seed", action="append", default=[])
    p2p_parser.add_argument("--testnet", action="store_true")

    node_parser = subparsers.add_parser("node-demo", help="run persistence + mempool demo")
    node_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")

    create_parser = subparsers.add_parser("wallet-create", help="create an encrypted wallet")
    create_parser.add_argument("--path", default="wallet.json")
    create_parser.add_argument("--password", required=True)

    show_parser = subparsers.add_parser("wallet-show", help="inspect an encrypted wallet")
    show_parser.add_argument("--path", default="wallet.json")
    show_parser.add_argument("--password", required=True)

    explorer_parser = subparsers.add_parser("explorer", help="run HTTP explorer")
    explorer_parser.add_argument("--db", default="axiomcash-node-fresh.sqlite3")
    explorer_parser.add_argument("--host", default="127.0.0.1")
    explorer_parser.add_argument("--port", type=int, default=8000)

    args = parser.parse_args()
    if args.command == "demo":
        demo()
    elif args.command == "p2p-demo":
        p2p_demo()
    elif args.command == "pool-demo":
        pool_demo()
    elif args.command == "finality-demo":
        finality_demo()
    elif args.command == "settlement-demo":
        pool_settlement_demo()
    elif args.command == "monitor-demo":
        monitoring_demo()
    elif args.command == "p2p-security-demo":
        p2p_security_demo()
    elif args.command == "interop-demo":
        interop_demo(args.path)
    elif args.command == "stark-demo":
        stark_demo()
    elif args.command == "nat-demo":
        nat_demo()
    elif args.command == "audit-demo":
        audit_demo()
    elif args.command == "governance-demo":
        governance_demo()
    elif args.command == "multiclient-demo":
        multiclient_demo()
    elif args.command == "evm-demo":
        evm_demo()
    elif args.command == "threat-demo":
        threat_demo()
    elif args.command == "mine":
        mine(args.db, args.address, args.blocks)
    elif args.command == "rpc-server":
        rpc_serve(args.db, args.address, args.host, args.port, args.token)
    elif args.command == "stratum-server":
        stratum_serve(args.db, args.address, args.host, args.port, args.password)
    elif args.command == "p2p-server":
        p2p_serve(args.db, args.host, args.port, args.seed, args.testnet)
    elif args.command == "node-demo":
        node_demo(args.db)
    elif args.command == "wallet-create":
        wallet_create(args.path, args.password)
    elif args.command == "wallet-show":
        wallet_show(args.path, args.password)
    elif args.command == "explorer":
        explorer_serve(args.db, args.host, args.port)
    else:
        parser.print_help()

def mine(db_path: str, miner_address: str, blocks: int) -> None:
    if blocks < 1 or blocks > 10000:
        raise ValueError("block count must be between 1 and 10000")
    chain, store = _load_chain(db_path)
    mined = _mine_with_store(chain, store, miner_address, blocks)
    store.close()
    print(f"mined={len(mined)} height={chain.height} tip={chain.tip.hash}")


def _mine_with_store(chain: Blockchain, store: BlockStore, miner_address: str, blocks: int) -> list[Block]:
    mined: list[Block] = []
    for _ in range(blocks):
        block, _ = chain.mine_block(miner_address)
        store.save_block(block, chain.height)
        store.save_state(chain)
        mined.append(block)
    return mined

def rpc_serve(db_path: str, payout_address: str, host: str, port: int, token: str) -> None:
    from .rpc import RpcServer, serve_rpc

    client = CoreClient(db_path)
    server = serve_rpc(RpcServer(client, payout_address, token), host, port)
    print(f"AxiomCash JSON-RPC at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        client.close()


def stratum_serve(db_path: str, payout_address: str, host: str, port: int, password: str) -> None:
    from .stratum import StratumService, serve_stratum

    client = CoreClient(db_path)
    service = StratumService(client, payout_address, password)

    async def run() -> None:
        server = await serve_stratum(service, host, port)
        print(f"AxiomCash Stratum at {host}:{port}")
        try:
            await server.wait_closed()
        except KeyboardInterrupt:
            pass
        finally:
            server.close()
            await server.wait_closed()

    try:
        asyncio.run(run())
    finally:
        client.close()


def p2p_serve(db_path: str, host: str, port: int, seeds: list[str], testnet: bool) -> None:
    from .p2p_daemon import P2PDaemon, P2PDaemonConfig, parse_seeds
    from .testnet import PROFILE

    client = (
        CoreClient(db_path, difficulty_bits=PROFILE.difficulty_bits, chain_id=PROFILE.chain_id)
        if testnet
        else CoreClient(db_path)
    )
    daemon = P2PDaemon(client, P2PDaemonConfig(host=host, port=port, seeds=parse_seeds(seeds)))
    print(f"AxiomCash P2P at {host}:{port} chain={client.chain.chain_id}")
    try:
        asyncio.run(daemon.run_forever())
    except KeyboardInterrupt:
        pass
    finally:
        client.close()


if __name__ == "__main__":
    main()
