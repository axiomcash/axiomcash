"""Minimal standard-library HTTP explorer for the AxiomCash prototype."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .core.chain import Blockchain
from .core.config import UNITS_PER_COIN
from .core.models import block_to_json, tx_to_json
from .node.persistence import BlockStore


def explorer_app(chain: Blockchain, store: BlockStore | None = None, metrics: object | None = None, health: object | None = None):
    def render(payload: Any) -> bytes:
        import json

        return json.dumps(payload, sort_keys=True).encode()

    def handle(path: str, query: dict[str, list[str]]) -> tuple[int, bytes, str]:
        if path == "/api/metrics":
            snapshot = metrics.snapshot() if metrics is not None else {}
            return 200, render(snapshot.to_json() if hasattr(snapshot, "to_json") else snapshot), "application/json"
        if path == "/api/health":
            if health is None:
                return 200, render({"healthy": True, "problems": []}), "application/json"
            healthy, problems = health.check()
            return 200 if healthy else 503, render({"healthy": healthy, "problems": problems}), "application/json"
        if path == "/api/status":
            return 200, render(
                {
                    "chain_id": chain.chain_id,
                    "height": chain.height,
                    "tip": chain.tip.hash,
                    "supply": chain.total_supply() / UNITS_PER_COIN,
                    "mempool": query.get("mempool", ["0"])[0],
                }
            ), "application/json"
        if path == "/api/blocks":
            limit = min(100, int(query.get("limit", ["20"])[0]))
            blocks = store.blocks(limit=limit) if store else list(reversed(chain.blocks[-limit:]))
            return 200, render(
                [block_to_json(block) for block in blocks]
            ), "application/json"
        if path.startswith("/api/block/"):
            raw = path.removeprefix("/api/block/")
            try:
                block = store.block(int(raw)) if store else chain.blocks[int(raw)]
            except (ValueError, IndexError):
                block = None
            if block is None:
                return 404, render({"error": "block not found"}), "application/json"
            return 200, render(block_to_json(block)), "application/json"
        if path.startswith("/api/tx/"):
            txid = path.removeprefix("/api/tx/")
            if store:
                row = store.transaction(txid)
            else:
                row = None
                for block in chain.blocks:
                    for tx in block.transactions:
                        if tx.txid == txid:
                            row = {"height": block.header.height, "transaction": tx_to_json(tx)}
                            break
                    if row:
                        break
            if row is None:
                return 404, render({"error": "transaction not found"}), "application/json"
            return 200, render(row), "application/json"
        if path.startswith("/api/address/"):
            address = path.removeprefix("/api/address/")
            txs = (
                store.transactions_for_address(address)
                if store
                else []
            )
            return 200, render(
                {
                    "address": address,
                    "balance": chain.balance(address) / UNITS_PER_COIN,
                    "transactions": txs,
                }
            ), "application/json"
        if path == "/":
            html = """<!doctype html><html><head><meta charset=\"utf-8\"><title>AxiomCash Explorer</title></head><body><h1>AxiomCash Explorer</h1><p id=\"status\"></p><script>fetch('/api/status').then(r=>r.json()).then(d=>document.getElementById('status').textContent=JSON.stringify(d));</script></body></html>"""
            return 200, html.encode(), "text/html; charset=utf-8"
        return 404, render({"error": "not found"}), "application/json"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            status, body, content_type = handle(
                parsed.path, parse_qs(parsed.query)
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def serve(chain: Blockchain, host: str = "127.0.0.1", port: int = 8000, store: BlockStore | None = None, metrics: object | None = None, health: object | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), explorer_app(chain, store, metrics, health))
