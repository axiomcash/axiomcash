"""Reference client implementation using the canonical core codec."""

from __future__ import annotations

from ..core.models import canonical_json, tx_to_json
from ..interop import client_identity


class ReferenceClient:
    name = "axiomcash-reference-py"

    def identity(self) -> dict[str, str]:
        return client_identity(self.name)

    def serialize_transaction(self, tx: object) -> str:
        return canonical_json(tx_to_json(tx)).decode()
