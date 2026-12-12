"""Stratum-style mining service backed by CoreClient block templates."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any

from .core_client import CoreClient
from .core.models import block_to_json
from .mining import TemplateBuilder
from .rpc import RpcError


@dataclass
class WorkerSession:
    worker: str
    authorized: bool = False


class StratumService:
    def __init__(self, client: CoreClient, payout_address: str, password: str = "") -> None:
        self.client = client
        self.templates = TemplateBuilder(client, payout_address)
        self.password = password
        self.job = self.templates.build()
        self.accepted = 0
        self.rejected = 0
        self.submissions: dict[str, str] = {}

    def refresh(self) -> None:
        if self.client.chain.tip.hash != self.job.previous_hash:
            self.job = self.templates.build()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        session = WorkerSession("anonymous")
        try:
            await self._send(writer, {"id": None, "method": "mining.set_difficulty", "params": [self.job.difficulty_bits]})
            await self._send(writer, self._notify())
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    message = json.loads(line.decode())
                    response = await self._dispatch(session, message)
                except (ValueError, KeyError, TypeError) as exc:
                    response = {"id": None, "error": [int(-32600), str(exc)], "result": None}
                await self._send(writer, response)
        finally:
            writer.close()
            await writer.wait_closed()

    def _notify(self) -> dict[str, Any]:
        return {
            "id": None,
            "method": "mining.notify",
            "params": [
                self.job.template_id,
                self.job.previous_hash,
                self.job.merkle_root,
                self.job.difficulty_bits,
                self.job.timestamp,
                True,
            ],
        }

    async def _dispatch(self, session: WorkerSession, message: dict[str, Any]) -> dict[str, Any]:
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params", [])
        if method == "mining.subscribe":
            return {"id": request_id, "error": None, "result": [[["mining.notify", "axc-stratum-v1"]], "extranonce1"]}
        if method == "mining.authorize":
            worker = str(params[0]) if params else "anonymous"
            password = str(params[1]) if len(params) > 1 else ""
            if self.password and password != self.password:
                return {"id": request_id, "error": [int(-32000), "unauthorized"], "result": False}
            session.worker = worker
            session.authorized = True
            return {"id": request_id, "error": None, "result": True}
        if method == "mining.submit":
            if not session.authorized:
                return {"id": request_id, "error": [int(-32000), "unauthorized"], "result": False}
            template_id = str(params[0])
            nonce = int(params[1], 16) if isinstance(params[1], str) else int(params[1])
            key = f"{session.worker}:{template_id}:{nonce}"
            if key in self.submissions:
                self.rejected += 1
                return {"id": request_id, "error": [int(-32000), "duplicate share"], "result": False}
            self.submissions[key] = session.worker
            self.refresh()
            result = self.templates.submit(template_id, nonce)
            if result["accepted"]:
                self.accepted += 1
                return {"id": request_id, "error": None, "result": True}
            self.rejected += 1
            return {"id": request_id, "error": [int(-32000), result["error"]], "result": False}
        return {"id": request_id, "error": [int(-32601), "method not found"], "result": None}

    async def _send(self, writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
        writer.write(json.dumps(message, sort_keys=True).encode() + b"\n")
        await writer.drain()


async def serve_stratum(service: StratumService, host: str = "0.0.0.0", port: int = 3333) -> asyncio.AbstractServer:
    return await asyncio.start_server(service.handle, host, port)
