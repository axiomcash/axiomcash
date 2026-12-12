"""Prototype wallet with encrypted keystore and UTXO-aware transaction building."""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
from hashlib import pbkdf2_hmac
import json
from pathlib import Path

from cryptography.fernet import Fernet

from .core.chain import Blockchain, ValidationError
from .core.config import UNITS_PER_COIN
from .core.crypto import ALGORITHM_NAMES, KeyPair, address_from_public_key, generate_keypair
from .core.models import Transaction, block_to_json, json_dumps


@dataclass(frozen=True)
class EncryptedKeyStore:
    algorithm_id: int
    address: str
    public_key: str
    salt: str
    ciphertext: str
    version: int = 1

    def to_json(self) -> dict[str, object]:
        payload = asdict(self)
        payload["_kind"] = "axiomcash.keystore.v1"
        return payload

    @classmethod
    def from_json(cls, data: dict[str, object]) -> "EncryptedKeyStore":
        if data.get("_kind") != "axiomcash.keystore.v1":
            raise ValueError("unsupported keystore format")
        return cls(
            algorithm_id=int(str(data["algorithm_id"])),
            address=str(data["address"]),
            public_key=str(data["public_key"]),
            salt=str(data["salt"]),
            ciphertext=str(data["ciphertext"]),
            version=int(str(data.get("version", 1))),
        )


class Wallet:
    def __init__(self, keypair: KeyPair) -> None:
        self.keypair = keypair
        self.address = address_from_public_key(
            keypair.public_key, keypair.algorithm_id
        )

    @classmethod
    def generate(cls, algorithm_id: int | None = None) -> "Wallet":
        if algorithm_id is None:
            keypair = generate_keypair()
        else:
            keypair = generate_keypair(algorithm_id=algorithm_id)
        return cls(keypair)

    def save(self, path: str | Path, password: str) -> None:
        salt = __import__("secrets").token_bytes(16)
        key = base64.urlsafe_b64encode(
            pbkdf2_hmac("sha256", password.encode(), salt, 200_000, 32)
        )
        secret = json_dumps(
            {
                "private_key": self.keypair.private_key.hex(),
                "algorithm_id": self.keypair.algorithm_id,
            }
        )
        ciphertext = Fernet(key).encrypt(secret.encode()).decode()
        store = EncryptedKeyStore(
            algorithm_id=self.keypair.algorithm_id,
            address=self.address,
            public_key=self.keypair.public_key.hex(),
            salt=salt.hex(),
            ciphertext=ciphertext,
        )
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json_dumps(store.to_json()), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path, password: str) -> "Wallet":
        store = EncryptedKeyStore.from_json(
            json.loads(Path(path).read_text(encoding="utf-8"))
        )
        salt = bytes.fromhex(store.salt)
        key = base64.urlsafe_b64encode(
            pbkdf2_hmac("sha256", password.encode(), salt, 200_000, 32)
        )
        secret = json.loads(Fernet(key).decrypt(store.ciphertext.encode()).decode())
        if int(secret["algorithm_id"]) != store.algorithm_id:
            raise ValueError("keystore algorithm mismatch")
        keypair = KeyPair(
            public_key=bytes.fromhex(store.public_key),
            private_key=bytes.fromhex(secret["private_key"]),
            algorithm_id=store.algorithm_id,
        )
        wallet = cls(keypair)
        if wallet.address != store.address:
            raise ValueError("keystore address mismatch")
        return wallet

    def balance(self, chain: Blockchain) -> int:
        return chain.balance(self.address)

    def build_transaction(
        self,
        chain: Blockchain,
        recipient: str,
        amount: int,
        fee: int | None = None,
    ) -> Transaction:
        if amount <= 0:
            raise ValidationError("amount must be positive")
        if fee is None:
            probe = Transaction(outputs=(), fee=0)
            fee = max(1000, chain.minimum_fee(probe))
        return chain.build_transaction(
            self.keypair, [(recipient, amount)], fee=fee
        )

    def describe(self) -> dict[str, object]:
        return {
            "address": self.address,
            "algorithm": ALGORITHM_NAMES[self.keypair.algorithm_id],
            "public_key_hash": __import__("hashlib").sha256(
                self.keypair.public_key
            ).hexdigest()[:16],
        }
