from __future__ import annotations

from pathlib import Path
import tempfile

from axiomcash.accounting import InMemoryAccounts, PayoutService
from axiomcash.core_client import CoreClient
from axiomcash.rpc import RpcServer
from axiomcash.stratum import StratumService
from axiomcash.testnet import PROFILE, open_testnet_client


PAYOUT = "axc1pq023cb255d0351af468c7fbad647eb1fa57e86e73f464cf1b46"


def test_rpc_getblocktemplate_and_submitblock() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        client = CoreClient(Path(tmp) / "node.sqlite3")
        server = RpcServer(client, PAYOUT)
        template = server.dispatch("getblocktemplate", [])
        assert template["height"] == 1
        assert server.dispatch("getblockchaininfo", [])["height"] == 0

        nonce = 0
        while not client.chain.meets_target(
            __import__("axiomcash.core.models", fromlist=["BlockHeader"]).BlockHeader(
                version=1,
                height=template["height"],
                previous_hash=template["previous_hash"],
                merkle_root=template["merkle_root"],
                timestamp=template["timestamp"],
                difficulty_bits=template["difficulty_bits"],
                nonce=nonce,
            ).hash,
            template["difficulty_bits"],
        ):
            nonce += 1
        result = server.dispatch("submitblock", [{"template_id": template["id"], "nonce": nonce}])
        assert result["accepted"] is True
        assert result["height"] == 1
        client.close()


def test_rpc_auth_and_payout_workflow() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        client = CoreClient(Path(tmp) / "node.sqlite3")
        server = RpcServer(client, PAYOUT, auth_token="secret")
        bad = server.handle({"jsonrpc": "2.0", "id": 1, "method": "getblockchaininfo", "params": []}, None)
        assert bad["error"]["code"] == -32000
        ok = server.handle({"jsonrpc": "2.0", "id": 1, "method": "getblockchaininfo", "params": []}, "Bearer secret")
        assert ok["result"]["height"] == 0
        client.close()

    accounts = InMemoryAccounts()
    accounts.credit("worker", 20_000_000_000, "test")
    payouts = PayoutService(accounts, Path("hot.dat"), Path("cold.dat"))
    request = payouts.request("worker", PAYOUT, 15_000_000_000)
    assert request.state == "pending_approval"
    payouts.approve(0)
    broadcast = payouts.broadcast(0)
    assert broadcast.state == "broadcast"
    assert accounts.balance("worker") == 5_000_000_000


def test_stratum_and_testnet_profile() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        client = CoreClient(Path(tmp) / "node.sqlite3")
        service = StratumService(client, PAYOUT)
        assert service.job.height == 1
        assert client.chain.chain_id == "axiomcash-mainnet-prototype-v1"
        client.close()

    with tempfile.TemporaryDirectory() as tmp:
        testnet = open_testnet_client(str(Path(tmp) / "testnet.sqlite3"))
        assert testnet.chain.chain_id == PROFILE.chain_id
        assert testnet.chain.difficulty_bits == PROFILE.difficulty_bits
        testnet.close()
