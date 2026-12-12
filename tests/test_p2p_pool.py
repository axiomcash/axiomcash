from __future__ import annotations

import asyncio
import json

from axiomcash.core.chain import Blockchain
from axiomcash.core.config import UNITS_PER_COIN
from axiomcash.core.crypto import generate_keypair, address_from_public_key
from axiomcash.core.models import block_to_json
from axiomcash.node import Mempool
from axiomcash.p2p import P2PNode
from axiomcash.pool import Job, MiningPool, hash_header, serve_pool


def test_p2p_full_sync() -> None:
    async def run() -> None:
        source = Blockchain(difficulty_bits=4)
        target = Blockchain(difficulty_bits=4)
        miner = generate_keypair()
        miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
        source_node = P2PNode(source, Mempool(source))
        target_node = P2PNode(target, Mempool(target))
        source_port = await source_node.start()
        await target_node.start()
        target_node.add_peer("127.0.0.1", source_port)
        for _ in range(4):
            source.mine_block(miner_address)
        await target_node.sync_from_peers()
        assert target.height == source.height == 4
        assert target.state_root() == source.state_root()
        await source_node.stop()
        await target_node.stop()

    asyncio.run(run())


def test_p2p_transaction_gossip() -> None:
    async def run() -> None:
        chain = Blockchain(difficulty_bits=4)
        miner = generate_keypair()
        miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
        for _ in range(201):
            chain.mine_block(miner_address)
        node = P2PNode(chain, Mempool(chain))
        port = await node.start()
        recipient = generate_keypair()
        recipient_address = address_from_public_key(
            recipient.public_key, recipient.algorithm_id
        )
        tx = chain.build_transaction(
            miner, [(recipient_address, 2 * UNITS_PER_COIN)], fee=1000
        )
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        from axiomcash.core.models import tx_to_json

        await node._send(
            writer,
            {"type": "tx", "transaction": tx_to_json(tx)},
        )
        response = await node._receive(reader)
        assert response["type"] == "ok"
        assert len(node.mempool) == 1
        writer.close()
        await writer.wait_closed()
        await node.stop()

    asyncio.run(run())


def test_pool_share_acceptance_and_rejection() -> None:
    chain = Blockchain(difficulty_bits=4)
    miner = generate_keypair()
    miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
    pool = MiningPool(chain, miner_address, share_bits=10)
    job = pool.new_job()
    nonce = 0
    while True:
        digest = hash_header(job, nonce)
        if pool._meets_share_target(digest):
            break
        nonce += 1
    share = __import__("axiomcash.pool", fromlist=["Share"]).Share(
        job_id=job.job_id, nonce=nonce
    )
    assert pool.submit(share)[0] is True
    stale = __import__("axiomcash.pool", fromlist=["Share"]).Share(
        job_id="old", nonce=nonce
    )
    assert pool.submit(stale)[0] is False


def test_pool_socket_protocol() -> None:
    async def run() -> None:
        chain = Blockchain(difficulty_bits=4)
        miner = generate_keypair()
        miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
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
        submit = json.dumps(
            {
                "type": "mining.submit",
                "params": {"job_id": job.job_id, "nonce": nonce, "worker": "test"},
            }
        ).encode() + b"\n"
        writer.write(submit)
        await writer.drain()
        response = json.loads((await reader.readline()).decode())
        assert response["result"] is True
        writer.close()
        await writer.wait_closed()
        server.close()
        await server.wait_closed()

    asyncio.run(run())
