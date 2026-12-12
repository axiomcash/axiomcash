"""Cryptographic helpers for the AxiomCash research prototype.

Transaction authentication uses standard post-quantum signature algorithms
from the pqcrypto package. Hashing, commitments, and placeholder ZK helpers
remain prototype-grade unless explicitly stated otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib

from pqcrypto.sign import ml_dsa_44, ml_dsa_65, ml_dsa_87, slh_dsa_sha2_128s

DOMAIN_BLOCK = b"axiomcash:block:v1"
DOMAIN_TX = b"axiomcash:tx:v1"
DOMAIN_ADDRESS = b"axiomcash:address:v1"
DOMAIN_NOTE = b"axiomcash:note:v1"
DOMAIN_NULLIFIER = b"axiomcash:nullifier:v1"
DOMAIN_CONTRACT = b"axiomcash:contract:v1"
DOMAIN_SIG_CONTEXT = b"axiomcash:transaction-signature:v1"
DOMAIN_SCRIPT_HASH = b"axiomcash:script-hash:v1"

ALGORITHM_IDS = {
    "ML-DSA-44": 0x01,
    "ML-DSA-65": 0x02,
    "ML-DSA-87": 0x03,
    "SLH-DSA-SHA2-128s": 0x04,
    "ML-KEM-768": 0x11,
    "STARK-FRI-128pq": 0x21,
}
ALGORITHM_NAMES = {value: key for key, value in ALGORITHM_IDS.items()}
DEFAULT_ALGORITHM_ID = ALGORITHM_IDS["ML-DSA-65"]
HIGH_SECURITY_ALGORITHM_ID = ALGORITHM_IDS["SLH-DSA-SHA2-128s"]

_SIGNATURE_MODULES = {
    ALGORITHM_IDS["ML-DSA-44"]: ml_dsa_44,
    ALGORITHM_IDS["ML-DSA-65"]: ml_dsa_65,
    ALGORITHM_IDS["ML-DSA-87"]: ml_dsa_87,
    ALGORITHM_IDS["SLH-DSA-SHA2-128s"]: slh_dsa_sha2_128s,
}


@dataclass(frozen=True)
class KeyPair:
    public_key: bytes
    private_key: bytes
    algorithm_id: int = DEFAULT_ALGORITHM_ID


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def hash_256(*parts: bytes | int | str) -> bytes:
    hasher = hashlib.sha256()
    for part in parts:
        if isinstance(part, int):
            hasher.update(part.to_bytes(8, "big", signed=False))
        elif isinstance(part, str):
            hasher.update(part.encode("utf-8"))
        else:
            hasher.update(part)
    return hasher.digest()


def hash_hex(*parts: bytes | int | str) -> str:
    return hash_256(*parts).hex()


def _signature_module(algorithm_id: int):
    try:
        return _SIGNATURE_MODULES[algorithm_id]
    except KeyError as exc:
        raise ValueError(f"unsupported signature algorithm id: {algorithm_id}") from exc


def generate_keypair(
    seed: bytes | None = None, algorithm_id: int = DEFAULT_ALGORITHM_ID
) -> KeyPair:
    """Generate a real PQ keypair; seed is ignored by pqcrypto keygen."""
    module = _signature_module(algorithm_id)
    public_key, private_key = module.keygen()
    return KeyPair(
        public_key=public_key,
        private_key=private_key,
        algorithm_id=algorithm_id,
    )


def signature_cost(algorithm_id: int) -> int:
    """Relative consensus weight for a signature, calibrated from sizes."""
    module = _signature_module(algorithm_id)
    return module.SIGNATURE_SIZE + module.PUBLIC_KEY_SIZE


def address_from_public_key(public_key: bytes, algorithm_id: int) -> str:
    """Bech32-like PQ address: HRP | algo byte | 20-byte hash | 4-byte checksum.

    The checksum catches typos before broadcast. The algorithm byte keeps
    address validation tied to the exact signature parameter set.
    """
    payload = hash_256(
        DOMAIN_ADDRESS,
        algorithm_id.to_bytes(1, "big", signed=False),
        public_key,
    )[:20]
    body = algorithm_id.to_bytes(1, "big", signed=False) + payload
    checksum = hash_256(b"axiomcash:address:checksum:v1", body)[:4]
    return "axc1pq" + (body + checksum).hex()


def decode_address(address: str) -> tuple[int, bytes]:
    if not address.startswith("axc1pq"):
        raise ValueError("invalid address prefix")
    raw = bytes.fromhex(address[6:])
    if len(raw) != 25:
        raise ValueError("invalid address length")
    body, checksum = raw[:21], raw[21:]
    expected = hash_256(b"axiomcash:address:checksum:v1", body)[:4]
    if checksum != expected:
        raise ValueError("invalid address checksum")
    algorithm_id = body[0]
    if algorithm_id not in _SIGNATURE_MODULES:
        raise ValueError("unsupported address algorithm")
    return algorithm_id, body[1:]


def script_hash(public_key: bytes, algorithm_id: int) -> bytes:
    decode_address(address_from_public_key(public_key, algorithm_id))
    return hash_256(DOMAIN_SCRIPT_HASH, algorithm_id, public_key)


def _context(message: bytes) -> bytes:
    return DOMAIN_SIG_CONTEXT + hash_256(message)


def sign(message: bytes, keypair: KeyPair) -> bytes:
    module = _signature_module(keypair.algorithm_id)
    return module.sign(keypair.private_key, _context(message))


def verify(
    message: bytes,
    signature: bytes,
    public_key: bytes,
    algorithm_id: int,
) -> bool:
    module = _signature_module(algorithm_id)
    if len(signature) != module.SIGNATURE_SIZE:
        return False
    if len(public_key) != module.PUBLIC_KEY_SIZE:
        return False
    try:
        module.verify(public_key, _context(message), signature)
        return True
    except Exception:
        return False


def merkle_root(leaves: list[bytes]) -> bytes:
    if not leaves:
        return b"\x00" * 32
    level = [hash_256(DOMAIN_TX, leaf) for leaf in leaves]
    while len(level) > 1:
        next_level: list[bytes] = []
        for index in range(0, len(level), 2):
            left = level[index]
            right = level[index + 1] if index + 1 < len(level) else left
            next_level.append(hash_256(b"axiomcash:merkle:node", left, right))
        level = next_level
    return level[0]
