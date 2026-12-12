"""Blockchain state transition and mining prototype."""

from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy

from .config import (
    CHAIN_ID,
    COINBASE_MATURITY,
    DIFFICULTY_ADJUSTMENT_INTERVAL,
    FUTURE_BLOCK_TIME_LIMIT_SECONDS,
    MAX_BLOCK_BYTES,
    MAX_BLOCK_GAS,
    MAX_BLOCK_SIGNATURE_OPS,
    MAX_SUPPLY,
    MAX_TRANSACTION_BYTES,
    MAX_TRANSACTIONS_PER_BLOCK,
    MAX_CONTRACT_GAS,
    TARGET_BLOCK_TIME_SECONDS,
    block_subsidy,
)
from .crypto import (
    ALGORITHM_IDS,
    address_from_public_key,
    hash_256,
    merkle_root,
    signature_cost,
    sign,
    verify,
)
from .models import (
    Block,
    BlockHeader,
    ContractCall,
    ContractState,
    OutPoint,
    ShieldedNote,
    ShieldedOutput,
    ShieldedSpend,
    Transaction,
    TxInput,
    TxOutput,
    canonical_json,
)
from .vm import ContractVM
from .zk import verify_spend_proof


class ValidationError(Exception):
    pass


DISABLED_ALGORITHM_IDS: frozenset[int] = frozenset()


def _coinbase(
    reward: int,
    address: str,
    height: int,
    outputs: list[tuple[str, int]] | tuple[tuple[str, int], ...] | None = None,
) -> Transaction:
    payouts = tuple(outputs) if outputs is not None else ((address, reward),)
    if sum(value for _, value in payouts) != reward:
        raise ValidationError("coinbase payout total must equal reward")
    tx_outputs = tuple(
        TxOutput(value=value, address=recipient, created_height=height)
        for recipient, value in payouts
    )
    return Transaction(
        inputs=(TxInput(OutPoint("00" * 32, 0xFFFFFFFF), b"", b"", 0),),
        outputs=tx_outputs,
        coinbase_height=height,
    )


def _spend_message(tx: Transaction, outpoint: OutPoint, output: TxOutput) -> bytes:
    return canonical_json(
        {
            "chain_id": CHAIN_ID,
            "nonce": tx.nonce,
            "outpoint": (outpoint.txid, outpoint.index),
            "output": (output.value, output.address),
            "outputs": [[item.value, item.address] for item in tx.outputs],
            "shielded_outputs": [item.commitment.hex() for item in tx.shielded_outputs],
            "contract": (
                [
                    tx.contract_call.contract,
                    tx.contract_call.method,
                    tx.contract_call.gas_limit,
                ]
                if tx.contract_call
                else None
            ),
        }
    )


def _sorted_hex(items: set[bytes]) -> list[str]:
    return sorted(item.hex() for item in items)


@dataclass
class Blockchain:
    difficulty_bits: int = 20
    blocks: list[Block] = field(default_factory=list)
    utxos: dict[OutPoint, TxOutput] = field(default_factory=dict)
    nullifiers: set[bytes] = field(default_factory=set)
    commitments: set[bytes] = field(default_factory=set)
    spent_txids: set[str] = field(default_factory=set)
    coinbase_txids: set[str] = field(default_factory=set)
    contracts: dict[str, ContractState] = field(default_factory=dict)
    total_minted: int = 0
    vm: ContractVM = field(default_factory=ContractVM)
    algorithm_bits: int = 32
    chain_id: str = CHAIN_ID
    disabled_algorithm_ids: frozenset[int] = DISABLED_ALGORITHM_IDS

    def __post_init__(self) -> None:
        if not self.blocks:
            self._create_genesis()

    def _create_genesis(self) -> None:
        header = BlockHeader(
            version=1,
            height=0,
            previous_hash="00" * 32,
            merkle_root=merkle_root([]).hex(),
            timestamp=0,
            difficulty_bits=self.difficulty_bits,
            nonce=0,
        )
        self.blocks.append(Block(header=header))

    @property
    def tip(self) -> Block:
        return self.blocks[-1]

    @property
    def height(self) -> int:
        return self.tip.header.height

    def target_prefix(self, difficulty_bits: int | None = None) -> bytes:
        bits = difficulty_bits if difficulty_bits is not None else self.difficulty_bits
        if bits < 0 or bits > self.algorithm_bits:
            raise ValidationError("difficulty bits out of range")
        full_bytes = bits // 8
        remainder = bits % 8
        prefix = b"\x00" * full_bytes
        if remainder:
            prefix += bytes([0xFF << (8 - remainder) & 0xFF])
        return prefix

    def meets_target(self, block_hash: str, difficulty_bits: int | None = None) -> bool:
        return bytes.fromhex(block_hash).startswith(self.target_prefix(difficulty_bits))

    def total_supply(self) -> int:
        return sum(output.value for output in self.utxos.values())

    def balance(self, address: str) -> int:
        return sum(
            output.value
            for output in self.utxos.values()
            if output.address == address
            and self.height - output.created_height >= COINBASE_MATURITY
        )

    def spendable_utxos(self, address: str) -> list[tuple[OutPoint, TxOutput]]:
        return [
            (outpoint, output)
            for outpoint, output in self.utxos.items()
            if output.address == address
            and self.height - output.created_height >= COINBASE_MATURITY
        ]

    def median_time_past(self, height: int | None = None) -> int:
        end = self.height if height is None else height
        timestamps = sorted(
            block.header.timestamp for block in self.blocks[: end + 1]
        )
        if not timestamps:
            return 0
        return timestamps[len(timestamps) // 2]

    def state_root(self) -> str:
        return hash_256(
            canonical_json(
                {
                    "utxos": [
                        [
                            outpoint.txid,
                            outpoint.index,
                            output.value,
                            output.address,
                            output.created_height,
                        ]
                        for outpoint, output in sorted(
                            self.utxos.items(),
                            key=lambda item: (item[0].txid, item[0].index),
                        )
                    ],
                    "nullifiers": _sorted_hex(self.nullifiers),
                    "commitments": _sorted_hex(self.commitments),
                    "spent_txids": sorted(self.spent_txids),
                    "coinbase_txids": sorted(self.coinbase_txids),
                    "contracts": {
                        key: value.serialize().hex()
                        for key, value in sorted(self.contracts.items())
                    },
                }
            )
        ).hex()

    def tx_weight(self, tx: Transaction) -> int:
        return len(tx.serialize()) + self.signature_weight(tx)

    def contract_gas(self, tx: Transaction) -> int:
        if tx.contract_call is None:
            return 0
        return len(tx.contract_call.payload) * 4 + tx.contract_call.gas_limit

    def signature_weight(self, tx: Transaction) -> int:
        return sum(signature_cost(algorithm_id) for algorithm_id in self.algorithm_ids(tx))

    def algorithm_ids(self, tx: Transaction) -> list[int]:
        return [item.algorithm_id for item in tx.inputs if item.algorithm_id]

    def minimum_fee(self, tx: Transaction) -> int:
        weight = self.tx_weight(tx)
        return max(1, (weight + 999) // 1000)

    def validate_resources(self, tx: Transaction) -> None:
        if len(tx.serialize()) > MAX_TRANSACTION_BYTES:
            raise ValidationError("transaction too large")
        if self.contract_gas(tx) > MAX_CONTRACT_GAS:
            raise ValidationError("contract gas limit too high")

    def validate_block_resources(self, block: Block) -> None:
        if len(block.transactions) > MAX_TRANSACTIONS_PER_BLOCK:
            raise ValidationError("too many transactions")
        signature_ops = 0
        block_bytes = 0
        total_gas = 0
        for tx in block.transactions:
            self.validate_resources(tx)
            signature_ops += len(tx.inputs)
            block_bytes += self.tx_weight(tx)
            total_gas += self.contract_gas(tx)
        if signature_ops > MAX_BLOCK_SIGNATURE_OPS:
            raise ValidationError("too many signature operations")
        if block_bytes > MAX_BLOCK_BYTES:
            raise ValidationError("block too large")
        if total_gas > MAX_BLOCK_GAS:
            raise ValidationError("block gas limit exceeded")

    def build_transaction(
        self,
        keypair,
        outputs: list[tuple[str, int]],
        fee: int = 0,
        shielded_outputs: list[tuple[str, int, bytes]] | None = None,
        shielded_spends: tuple[ShieldedSpend, ...] = (),
        contract_call: ContractCall | None = None,
        allow_negative_change: bool = False,
    ) -> Transaction:
        address = address_from_public_key(keypair.public_key, keypair.algorithm_id)
        selected: list[tuple[OutPoint, TxOutput]] = []
        total = 0
        shielded_outputs = shielded_outputs or []
        needed = (
            sum(value for _, value in outputs)
            + sum(value for _, value, _ in shielded_outputs)
            + fee
            - sum(spend.value for spend in shielded_spends)
        )
        if needed < 0 and not allow_negative_change:
            raise ValidationError("negative transaction value")
        if needed > 0:
            for outpoint, output in sorted(
                self.spendable_utxos(address), key=lambda item: item[1].value, reverse=True
            ):
                selected.append((outpoint, output))
                total += output.value
                if total >= needed:
                    break
            if total < needed:
                raise ValidationError(f"insufficient balance: need {needed}, have {total}")

        tx_outputs = [TxOutput(value=value, address=addr) for addr, value in outputs]
        if total > needed:
            tx_outputs.append(TxOutput(value=total - needed, address=address))
        output_tuple = tuple(tx_outputs)
        shielded_tuple = tuple(
            ShieldedOutput(
                commitment=ShieldedNote(recipient, value, randomness).commitment,
                encrypted_note=hash_256(
                    b"axiomcash:encrypted-note",
                    recipient.encode(),
                    str(value).encode(),
                    randomness,
                ),
            )
            for recipient, value, randomness in shielded_outputs
        )

        nonce = max(
            (
                output.nonce + 1
                for outpoint, output in self.utxos.items()
                if output.address == address
            ),
            default=0,
        )
        unsigned = Transaction(
            inputs=(),
            outputs=output_tuple,
            shielded_spends=shielded_spends,
            shielded_outputs=shielded_tuple,
            contract_call=contract_call,
            fee=fee,
            version=2,
            chain_id=self.chain_id,
            nonce=nonce,
        )
        tx_inputs: list[TxInput] = []
        for outpoint, output in selected:
            message = _spend_message(unsigned, outpoint, output)
            tx_inputs.append(
                TxInput(
                    outpoint=outpoint,
                    public_key=keypair.public_key,
                    signature=sign(message, keypair),
                    algorithm_id=keypair.algorithm_id,
                )
            )
        return Transaction(
            inputs=tuple(tx_inputs),
            outputs=output_tuple,
            shielded_spends=shielded_spends,
            shielded_outputs=shielded_tuple,
            contract_call=contract_call,
            fee=fee,
            version=unsigned.version,
            chain_id=unsigned.chain_id,
            nonce=unsigned.nonce,
            lock_time=unsigned.lock_time,
        )

    def validate_transaction(
        self,
        tx: Transaction,
        height: int,
        is_coinbase: bool = False,
        block_time: int | None = None,
    ) -> None:
        if tx.version != 2:
            raise ValidationError("unsupported transaction version")
        if tx.chain_id != self.chain_id:
            raise ValidationError("wrong chain id")
        self.validate_resources(tx)
        if not is_coinbase and tx.txid in self.spent_txids:
            raise ValidationError("transaction id already spent")
        if tx.fee < 0:
            raise ValidationError("negative fee")
        if tx.fee < self.minimum_fee(tx) and not is_coinbase:
            raise ValidationError("fee below size-based minimum")
        if any(output.value < 0 for output in tx.outputs):
            raise ValidationError("negative output value")
        if lock_time := tx.lock_time:
            reference_time = block_time if block_time is not None else self.median_time_past()
            if height < lock_time:
                raise ValidationError("lock time not reached by height")
            if lock_time > reference_time and lock_time >= 500_000_000:
                raise ValidationError("lock time not reached by time")

        input_total = 0
        seen_outpoints: set[OutPoint] = set()
        for tx_input in tx.inputs:
            outpoint = tx_input.outpoint
            if outpoint in seen_outpoints:
                raise ValidationError("duplicate input")
            seen_outpoints.add(outpoint)
            if is_coinbase:
                if outpoint.index != 0xFFFFFFFF:
                    raise ValidationError("invalid coinbase input")
                continue
            if tx_input.algorithm_id in self.disabled_algorithm_ids:
                raise ValidationError("disabled signature algorithm")
            if tx_input.algorithm_id not in ALGORITHM_IDS.values():
                raise ValidationError("unknown signature algorithm")
            output = self.utxos.get(outpoint)
            if output is None:
                raise ValidationError(f"unknown outpoint {outpoint.txid}:{outpoint.index}")
            if height - output.created_height < COINBASE_MATURITY:
                raise ValidationError("coinbase output is immature")
            expected_address = address_from_public_key(
                tx_input.public_key, tx_input.algorithm_id
            )
            if expected_address != output.address:
                raise ValidationError("public key does not match output address")
            message = _spend_message(tx, outpoint, output)
            if not verify(
                message,
                tx_input.signature,
                tx_input.public_key,
                tx_input.algorithm_id,
            ):
                raise ValidationError("invalid signature")
            input_total += output.value

        if not is_coinbase and not tx.inputs and not tx.shielded_spends:
            raise ValidationError("transaction has no inputs")

        output_total = (
            sum(output.value for output in tx.outputs)
            + sum(output.value for output in tx.shielded_outputs)
        )
        shielded_input_total = sum(spend.value for spend in tx.shielded_spends)
        if not is_coinbase and input_total + shielded_input_total != output_total + tx.fee:
            raise ValidationError("value is not conserved")

        seen_nullifiers: set[bytes] = set()
        for spend in tx.shielded_spends:
            if spend.nullifier in seen_nullifiers or spend.nullifier in self.nullifiers:
                raise ValidationError("nullifier already spent")
            if not verify_spend_proof(
                spend.commitment,
                spend.nullifier,
                spend.proof,
                canonical_json(
                    {
"chain_id": self.chain_id,
"txid": tx.core_txid,
"value": spend.value,
"nullifier": spend.nullifier.hex(),
"commitment": spend.commitment.hex(),
                    }
                ),
            ):
                raise ValidationError("invalid shielded spend proof")
            seen_nullifiers.add(spend.nullifier)

        for output in tx.shielded_outputs:
            if len(output.commitment) != 32 or output.commitment in self.commitments:
                raise ValidationError("invalid or duplicate shielded commitment")

        if tx.contract_call is not None and tx.contract_call.gas_limit < 0:
            raise ValidationError("invalid gas limit")

    def validate_transactions(self, block: Block, coinbase: Transaction) -> None:
        txids = [tx.txid for tx in block.transactions]
        if len(set(txids)) != len(txids):
            raise ValidationError("duplicate transaction id")
        seen_outpoints: set[OutPoint] = set()
        for tx in block.transactions:
            for item in tx.inputs:
                if item.outpoint in seen_outpoints:
                    raise ValidationError("duplicate transaction input")
                seen_outpoints.add(item.outpoint)
        if coinbase.txid in self.coinbase_txids:
            raise ValidationError("duplicate coinbase transaction id")
        for tx in block.transactions:
            self.validate_transaction(
                tx,
                block.header.height,
                is_coinbase=tx is coinbase,
                block_time=block.header.timestamp,
            )

    def apply_transaction(
        self, tx: Transaction, height: int, is_coinbase: bool = False
    ) -> None:
        for tx_input in tx.inputs:
            if not is_coinbase:
                self.utxos.pop(tx_input.outpoint, None)
        for index, output in enumerate(tx.outputs):
            self.utxos[OutPoint(tx.txid, index)] = TxOutput(
                value=output.value,
                address=output.address,
                created_height=height,
                nonce=tx.nonce,
            )
        if not is_coinbase:
            self.spent_txids.add(tx.txid)
        for spend in tx.shielded_spends:
            self.nullifiers.add(spend.nullifier)
            self.commitments.discard(spend.commitment)
        for output in tx.shielded_outputs:
            self.commitments.add(output.commitment)
        if tx.contract_call is not None:
            contract = self.contracts.get(tx.contract_call.contract)
            if contract is not None:
                result = self.vm.execute(contract, tx.contract_call)
                if result.success:
                    self.contracts[tx.contract_call.contract] = result.state

    def validate_block_header(self, block: Block) -> None:
        header = block.header
        if header.version != 1:
            raise ValidationError("unsupported block version")
        if header.height != self.height + 1:
            raise ValidationError("non-sequential block")
        if header.previous_hash != self.tip.hash:
            raise ValidationError("previous hash mismatch")
        self.validate_block_time(header.timestamp)
        if header.difficulty_bits != self.next_difficulty_bits(header.timestamp):
            raise ValidationError("difficulty bits mismatch")
        if not self.meets_target(block.hash, header.difficulty_bits):
            raise ValidationError("proof of work invalid")

    def _snapshot(self) -> dict[str, object]:
        return {
            "blocks": list(self.blocks),
            "utxos": dict(self.utxos),
            "nullifiers": set(self.nullifiers),
            "commitments": set(self.commitments),
            "spent_txids": set(self.spent_txids),
            "coinbase_txids": set(self.coinbase_txids),
            "contracts": deepcopy(self.contracts),
            "total_minted": self.total_minted,
        }

    def _restore(self, snapshot: dict[str, object]) -> None:
        self.blocks = list(snapshot["blocks"])
        self.utxos = dict(snapshot["utxos"])
        self.nullifiers = set(snapshot["nullifiers"])
        self.commitments = set(snapshot["commitments"])
        self.spent_txids = set(snapshot["spent_txids"])
        self.coinbase_txids = set(snapshot["coinbase_txids"])
        self.contracts = deepcopy(snapshot["contracts"])
        self.total_minted = int(snapshot["total_minted"])

    def validate_block_time(self, timestamp: int) -> None:
        if timestamp <= self.tip.header.timestamp:
            raise ValidationError("timestamp must advance")
        if timestamp > self.tip.header.timestamp + FUTURE_BLOCK_TIME_LIMIT_SECONDS:
            raise ValidationError("timestamp too far in the future")
        if timestamp <= self.median_time_past():
            raise ValidationError("timestamp must exceed median time past")

    def mine_block(
        self,
        miner_address: str,
        transactions: list[Transaction] | None = None,
        timestamp: int | None = None,
        max_nonce: int = 2_000_000,
        coinbase_outputs: list[tuple[str, int]] | None = None,
    ) -> tuple[Block, int]:
        height = self.height + 1
        subsidy = block_subsidy(height)
        available = MAX_SUPPLY - self.total_minted
        coinbase_reward = min(subsidy, max(0, available))
        if coinbase_outputs is None:
            coinbase_outputs = [(miner_address, coinbase_reward)]
        coinbase = _coinbase(
            sum(value for _, value in coinbase_outputs),
            miner_address,
            height,
            outputs=coinbase_outputs,
        )
        pending = [coinbase, *(transactions or [])]
        block_time = timestamp or self.tip.header.timestamp + TARGET_BLOCK_TIME_SECONDS
        self.validate_block_time(block_time)

        for tx in pending:
            self.validate_transaction(
                tx, height, is_coinbase=tx is coinbase, block_time=block_time
            )

        merkle = merkle_root([tx.txid.encode() for tx in pending]).hex()
        adjusted_bits = self.next_difficulty_bits(block_time)
        nonce = 0
        while nonce < max_nonce:
            header = BlockHeader(
                version=1,
                height=height,
                previous_hash=self.tip.hash,
                merkle_root=merkle,
                timestamp=block_time,
                difficulty_bits=adjusted_bits,
                nonce=nonce,
            )
            if self.meets_target(header.hash, adjusted_bits):
                break
            nonce += 1
        else:
            raise ValidationError("no valid nonce found")

        block = Block(header=header, transactions=tuple(pending))
        self.apply_block(block)
        return block, nonce

    def apply_block(self, block: Block) -> None:
        snapshot = self._snapshot()
        try:
            self.validate_block_header(block)
            self.validate_block_resources(block)
            if not block.transactions:
                raise ValidationError("block has no coinbase")
            expected_merkle = merkle_root(
                [tx.txid.encode() for tx in block.transactions]
            ).hex()
            if expected_merkle != block.header.merkle_root:
                raise ValidationError("merkle root mismatch")

            coinbase = block.transactions[0]
            if (
                len(coinbase.inputs) != 1
                or coinbase.inputs[0].outpoint.index != 0xFFFFFFFF
            ):
                raise ValidationError("first transaction must be coinbase")
            if not coinbase.outputs or any(output.value < 0 for output in coinbase.outputs):
                raise ValidationError("invalid coinbase output")
            if coinbase.txid in self.coinbase_txids:
                raise ValidationError("duplicate coinbase transaction id")
            if coinbase.coinbase_height != block.header.height:
                raise ValidationError("invalid coinbase height")
            subsidy = block_subsidy(block.header.height)
            available = MAX_SUPPLY - self.total_minted
            if sum(output.value for output in coinbase.outputs) != min(subsidy, max(0, available)):
                raise ValidationError("invalid coinbase reward")

            self.validate_transactions(block, coinbase)

            for tx in block.transactions:
                self.apply_transaction(
                    tx, block.header.height, is_coinbase=tx is coinbase
                )
                if tx is coinbase:
                    self.coinbase_txids.add(tx.txid)
                    self.total_minted += sum(
                        output.value for output in tx.outputs
                    )
            self.blocks.append(block)
        except Exception:
            self._restore(snapshot)
            raise

    def next_difficulty_bits(self, timestamp: int) -> int:
        if self.height == 0 or self.height % DIFFICULTY_ADJUSTMENT_INTERVAL != 0:
            return self.difficulty_bits
        start_height = self.height - DIFFICULTY_ADJUSTMENT_INTERVAL + 1
        start = self.blocks[start_height].header.timestamp
        elapsed = max(1, timestamp - start)
        expected = DIFFICULTY_ADJUSTMENT_INTERVAL * TARGET_BLOCK_TIME_SECONDS
        ratio = elapsed / expected
        if ratio < 0.25:
            ratio = 0.25
        elif ratio > 4:
            ratio = 4
        shift = max(-8, min(8, int((1 - ratio) * 4)))
        return max(8, min(self.algorithm_bits, self.difficulty_bits + shift))

    def serialize_state(self) -> str:
        return canonical_json(
            {
                "height": self.height,
                "chain_id": self.chain_id,
                "difficulty_bits": self.difficulty_bits,
                "total_minted": self.total_minted,
                "state_root": self.state_root(),
                "utxos": [
                    [outpoint.txid, outpoint.index, output.value, output.address]
                    for outpoint, output in self.utxos.items()
                ],
                "nullifiers": _sorted_hex(self.nullifiers),
                "commitments": _sorted_hex(self.commitments),
                "contracts": {
                    key: state.serialize().hex()
                    for key, state in self.contracts.items()
                },
            }
        )
