"""Independent client implementation using only wire-format field access."""

from __future__ import annotations

import json

from ..interop import client_identity


class InteropClient:
    name = "axiomcash-interop-mini"

    def identity(self) -> dict[str, str]:
        return client_identity(self.name, "1.0.0")

    def serialize_transaction(self, tx: object) -> str:
        return json.dumps(tx.__dict__, sort_keys=True, separators=(",", ":"), default=str)
