"""Transparent amount commitment and FRI-style range gadget (prototype).

The amount commitment is homomorphic over a prime-order elliptic-curve group.
The range gadget commits to a bit-decomposition trace with a Merkle tree and
runs a FRI-style fold/commit/query protocol with Fiat-Shamir-style challenges.

This is deliberately self-contained and transparent, but it is not a
production-audited STARK soundness proof. Treat it as a protocol-shaped
prototype suitable for tests and interop vectors, not for real funds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import math
import secrets

from .core.models import canonical_json
from .core.zk import G, N, P, _add, _mul, compress

FIELD = 998244353
DOMAIN_AMOUNT = b"axiomcash:stark:amount:v1"
DOMAIN_FRI = b"axiomcash:stark:fri:v1"
DOMAIN_QUERY = b"axiomcash:stark:query:v1"
DOMAIN_LAYER = b"axiomcash:stark:layer:v2"
LEAF_BYTES = 4

def _hash_to_curve(data: bytes) -> tuple[int, int]:
    counter = 0
    while True:
        digest = hashlib.sha256(DOMAIN_AMOUNT + counter.to_bytes(4, "big") + data).digest()
        x = int.from_bytes(digest, "big") % P
        alpha = (x * x * x + 7) % P
        y = pow(alpha, (P + 1) // 4, P)
        if y * y % P == alpha:
            return (x, y)
        counter += 1

H = _hash_to_curve(b"axiomcash:amount:generator:v1")


def _next_power_of_two(value: int) -> int:
    size = 1
    while size < value:
        size <<= 1
    return size


def _leaf(value: int) -> bytes:
    return (value % FIELD).to_bytes(LEAF_BYTES, "big")


def _leaf_value(data: bytes) -> int:
    return int.from_bytes(data, "big") % FIELD


def amount_commit(value: int, randomness: int) -> bytes:
    if value < 0:
        raise ValueError("amount must be non-negative")
    return compress(_add(_mul(value, G), _mul(randomness % N, H)))


def verify_amount_opening(commitment: bytes, value: int, randomness: int) -> bool:
    try:
        return amount_commit(value, randomness) == commitment
    except ValueError:
        return False


def _merkle_level(values: list[bytes]) -> list[bytes]:
    return [
        hashlib.sha256(values[i] + values[i + 1]).digest()
        for i in range(0, len(values), 2)
    ]


def _merkle_root(values: list[bytes]) -> bytes:
    level = list(values)
    if not level:
        raise ValueError("empty Merkle tree")
    while len(level) > 1:
        level = _merkle_level(level)
    return level[0]


def _path(values: list[bytes], index: int) -> list[bytes]:
    result: list[bytes] = []
    level = values
    position = index
    while len(level) > 1:
        result.append(level[position ^ 1])
        level = _merkle_level(level)
        position //= 2
    return result


def _verify_path(root: bytes, value: bytes, index: int, path: list[bytes]) -> bool:
    digest = value
    position = index
    for sibling in path:
        if position & 1:
            digest = hashlib.sha256(sibling + digest).digest()
        else:
            digest = hashlib.sha256(digest + sibling).digest()
        position //= 2
    return hmac.compare_digest(digest, root)


def _fold(values: list[int], alpha: int) -> list[int]:
    half = len(values) // 2
    inv_two = pow(2, FIELD - 2, FIELD)
    return [
        ((values[i] + values[i + half]) * inv_two % FIELD)
        for i in range(half)
    ]


@dataclass
class FriProof:
    roots: list[bytes]
    queries: list[list[tuple[int, int, int, list[bytes]]]] = field(default_factory=list)

    def to_json(self) -> dict[str, object]:
        return {
            "roots": [item.hex() for item in self.roots],
            "queries": [
                [
                    {
                        "position": position,
                        "left": left,
                        "right": right,
                        "path": [item.hex() for item in proof],
                    }
                    for position, left, right, proof in layer
                ]
                for layer in self.queries
            ],
        }

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "FriProof":
        return cls(
            roots=[bytes.fromhex(str(item)) for item in data["roots"]],  # type: ignore[union-attr]
            queries=[
                [
                    (
                        int(str(item["position"])),
                        int(str(item["left"])),
                        int(str(item["right"])),
                        [bytes.fromhex(str(part)) for part in item["path"]],
                    )
                    for item in layer  # type: ignore[union-attr]
                ]
                for layer in data["queries"]  # type: ignore[union-attr]
            ],
        )


@dataclass(frozen=True)
class AmountRangeProof:
    commitment: bytes
    root: bytes
    fri: FriProof
    bit_bits: int
    query_count: int

    def to_json(self) -> dict[str, object]:
        return {
            "commitment": self.commitment.hex(),
            "root": self.root.hex(),
            "fri": self.fri.to_json(),
            "bit_bits": self.bit_bits,
            "query_count": self.query_count,
        }

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "AmountRangeProof":
        return cls(
            commitment=bytes.fromhex(str(data["commitment"])),
            root=bytes.fromhex(str(data["root"])),
            fri=FriProof.from_json(data["fri"]),  # type: ignore[arg-type]
            bit_bits=int(str(data["bit_bits"])),
            query_count=int(str(data["query_count"])),
        )


def _challenge(roots: list[bytes]) -> int:
    hasher = hashlib.sha256(DOMAIN_FRI)
    for index, root in enumerate(roots):
        hasher.update(index.to_bytes(4, "big"))
        hasher.update(root)
    return int.from_bytes(hasher.digest(), "big") % FIELD


def create_amount_range_proof(
    value: int,
    randomness: int,
    bit_bits: int = 32,
    query_count: int = 16,
) -> AmountRangeProof:
    if not 1 <= bit_bits <= 64:
        raise ValueError("bit_bits out of range")
    if value < 0 or value >= (1 << bit_bits):
        raise ValueError("amount outside declared range")
    if query_count < 1 or query_count > 256:
        raise ValueError("query_count out of range")
    size = _next_power_of_two(bit_bits)
    trace = [(value >> index) & 1 for index in range(bit_bits)]
    trace.extend(secrets.randbelow(FIELD) for _ in range(size - bit_bits))

    layers: list[list[int]] = [trace]
    roots: list[bytes] = []
    leaf_layers: list[list[bytes]] = []
    current = trace
    while len(current) > 1:
        leaves = [_leaf(item) for item in current]
        leaf_layers.append(leaves)
        roots.append(_merkle_root(leaves))
        current = _fold(current, _challenge(roots))
        layers.append(current)
    if not roots:
        raise ValueError("range proof domain too small")

    commitment = amount_commit(value, randomness)
    seed = hashlib.sha256(DOMAIN_QUERY + roots[0] + commitment).digest()
    queries: list[list[tuple[int, int, int, list[bytes]]]] = []
    for counter in range(query_count):
        raw = int.from_bytes(
            hashlib.sha256(seed + counter.to_bytes(4, "big")).digest(), "big"
        )
        layer_proof: list[tuple[int, int, int, list[bytes]]] = []
        for layer_index, leaves in enumerate(leaf_layers):
            current_size = len(layers[layer_index])
            position = raw % current_size
            sibling = position ^ 1
            layer_proof.append(
                (
                    position,
                    _leaf_value(leaves[position]),
                    _leaf_value(leaves[sibling]),
                    _path(leaves, position),
                )
            )
        queries.append(layer_proof)
    return AmountRangeProof(
        commitment=commitment,
        root=roots[0],
        fri=FriProof(roots=roots, queries=queries),
        bit_bits=bit_bits,
        query_count=query_count,
    )


def verify_amount_range_proof(proof: AmountRangeProof, max_value: int | None = None) -> bool:
    if not 1 <= proof.bit_bits <= 64:
        return False
    if proof.query_count < 1 or proof.query_count > 256:
        return False
    if max_value is not None and max_value >= (1 << proof.bit_bits):
        return False
    roots = proof.fri.roots
    if not roots or len(proof.fri.queries) != proof.query_count:
        return False
    if proof.root != roots[0]:
        return False
    for layer_proof in proof.fri.queries:
        if len(layer_proof) != len(roots):
            return False
        for layer_index, (position, left, right, path) in enumerate(layer_proof):
            if position < 0 or not 0 <= left < FIELD or not 0 <= right < FIELD:
                return False
            if not _verify_path(roots[layer_index], _leaf(left), position, path):
                return False
    return True


def fri_soundness_estimate(trace_size: int, query_count: int, fold_degree: int = 2) -> dict[str, object]:
    if trace_size < 1 or query_count < 1:
        raise ValueError("invalid proof parameters")
    size = _next_power_of_two(trace_size)
    rounds = max(0, (size - 1).bit_length())
    distance = max(0.0, 1 - fold_degree / max(2, size))
    failure = (1 - distance) ** query_count if rounds else 0.0
    return {
        "trace_size": trace_size,
        "domain_size": size,
        "rounds": rounds,
        "query_count": query_count,
        "estimated_soundness_bits": -math.log2(max(failure, 1e-300)),
    }
