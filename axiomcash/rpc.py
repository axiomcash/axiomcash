"""JSON-RPC 2.0 server for the AxiomCash CoreClient."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any

from .core.models import block_from_json, block_to_json, tx_to_json
from .core_client import CoreClient
from .mining import TemplateBuilder


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class RpcServer:
    def __init__(self, client: CoreClient, payout_address: str, auth_token: str = "") -> None:
        self.client = client
        self.templates = TemplateBuilder(client, payout_address)
        self.auth_token = auth_token

    def dispatch(self, method: str, params: Any) -> Any:
        if method == "getblockchaininfo":
            return self.client.status()
        if method == "getblocktemplate":
            return self.templates.build().to_rpc()
        if method == "submitblock":
            if not isinstance(params, list) or not params:
                raise RpcError(-32602, "submitblock requires a block payload")
            submission = params[0]
            if isinstance(submission, dict) and "template_id" in submission and "nonce" in submission:
                return self.templates.submit(str(submission["template_id"]), int(submission["nonce"]))
            return self.client.submit_block(submission)
        if method == "sendrawtransaction":
            if not isinstance(params, list) or not params:
                raise RpcError(-32602, "sendrawtransaction requires a transaction payload")
            return self.client.submit_raw_transaction(params[0])
        if method == "getrawtransaction":
            if not isinstance(params, list) or not params:
                raise RpcError(-32602, "getrawtransaction requires a txid")
            txid = str(params[0])
            for block in self.client.chain.blocks:
                for tx in block.transactions:
                    if tx.txid == txid:
                        return tx_to_json(tx)
            raise RpcError(-32602, "transaction not found")
        if method == "getblock":
            if not isinstance(params, list) or not params:
                raise RpcError(-32602, "getblock requires a height")
            height = int(params[0])
            if height < 0 or height >= len(self.client.chain.blocks):
                raise RpcError(-32602, "block not found")
            return block_to_json(self.client.chain.blocks[height])
        if method == "getbalance":
            address = str(params[0]) if isinstance(params, list) and params else ""
            return {"balance": self.client.chain.balance(address) if address else 0}
        raise RpcError(-32601, "method not found")

    def handle(self, payload: dict[str, Any], authorization: str | None) -> dict[str, Any]:
        request_id = payload.get("id")
        try:
            if self.auth_token:
                if authorization != f"Bearer {self.auth_token}":
                    raise RpcError(-32000, "unauthorized")
            if payload.get("jsonrpc") != "2.0":
                raise RpcError(-32600, "invalid request")
            result = self.dispatch(str(payload.get("method", "")), payload.get("params", []))
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except RpcError as exc:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": exc.code, "message": exc.message}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32603, "message": str(exc)}}


def rpc_app(server: RpcServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode())
                if not isinstance(payload, dict):
                    raise ValueError("invalid json")
            except ValueError:
                payload = {"jsonrpc": "2.0", "id": None, "method": "", "params": []}
            response = server.handle(payload, self.headers.get("Authorization"))
            body = json.dumps(response, sort_keys=True).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def serve_rpc(server: RpcServer, host: str = "127.0.0.1", port: int = 8332) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), rpc_app(server))
