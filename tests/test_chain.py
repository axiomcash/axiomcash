from __future__ import annotations

from dataclasses import replace

import pytest

from axiomcash.core.config import (
    CHAIN_ID,
    FUTURE_BLOCK_TIME_LIMIT_SECONDS,
    MAX_SUPPLY,
    TARGET_BLOCK_TIME_SECONDS,
    UNITS_PER_COIN,
    MAX_CONTRACT_GAS,
    COINBASE_MATURITY,
    block_subsidy,
)
from axiomcash.core.chain import Blockchain, ValidationError, _coinbase as _coinbase_for_test
from axiomcash.core.crypto import (
    ALGORITHM_IDS,
    merkle_root,
    DEFAULT_ALGORITHM_ID,
    HIGH_SECURITY_ALGORITHM_ID,
    address_from_public_key,
    generate_keypair,
    sign,
    verify,
)
from axiomcash.core.models import (
    canonical_json,
    Block,
    BlockHeader,
    ContractCall,
    ContractState,
    ShieldedSpend,
    SpendProof,
    Transaction,
    TxInput,
    TxOutput,
)


def funded_chain(blocks: int = 201, difficulty_bits: int = 4) -> tuple[Blockchain, str, object]:
    chain = Blockchain(difficulty_bits=difficulty_bits)
    miner = generate_keypair(b"miner")
    miner_address = address_from_public_key(miner.public_key, miner.algorithm_id)
    for _ in range(blocks):
        chain.mine_block(miner_address)
    return chain, miner_address, miner


def fee_for(chain: Blockchain, tx: Transaction) -> int:
    return max(1, chain.minimum_fee(tx))


def with_fee(chain: Blockchain, tx: Transaction, keypair) -> Transaction:
    from axiomcash.core.chain import _spend_message

    fee = fee_for(chain, tx)
    outputs = list(tx.outputs)
    if outputs and outputs[-1].address == address_from_public_key(keypair.public_key, keypair.algorithm_id):
        outputs[-1] = replace(outputs[-1], value=outputs[-1].value - (fee - tx.fee))
    adjusted = replace(tx, fee=fee, outputs=tuple(outputs))
    tx_inputs = []
    for item in tx.inputs:
        output = chain.utxos[item.outpoint]
        message = _spend_message(adjusted, item.outpoint, output)
        tx_inputs.append(replace(item, signature=sign(message, keypair)))
    return replace(adjusted, inputs=tuple(tx_inputs))


def test_default_signature_is_post_quantum() -> None:
    keypair = generate_keypair(b"pq")
    message = b"axiomcash post-quantum transaction"
    signature = sign(message, keypair)
    assert keypair.algorithm_id == DEFAULT_ALGORITHM_ID
    assert keypair.algorithm_id == ALGORITHM_IDS["ML-DSA-65"]
    assert verify(message, signature, keypair.public_key, keypair.algorithm_id)
    assert not verify(b"tampered", signature, keypair.public_key, keypair.algorithm_id)


def test_high_security_signature_is_post_quantum() -> None:
    keypair = generate_keypair(b"slh", algorithm_id=HIGH_SECURITY_ALGORITHM_ID)
    message = b"cold wallet authorization"
    signature = sign(message, keypair)
    assert keypair.algorithm_id == ALGORITHM_IDS["SLH-DSA-SHA2-128s"]
    assert verify(message, signature, keypair.public_key, keypair.algorithm_id)
    assert not verify(b"tampered", signature, keypair.public_key, keypair.algorithm_id)


def test_supply_schedule_sums_to_cap() -> None:
    assert sum(block_subsidy(height) for height in range(32 * 210_000)) < MAX_SUPPLY
    assert block_subsidy(32 * 210_000) == 0
    assert MAX_SUPPLY == 10_500_000 * UNITS_PER_COIN


def test_coinbase_maturity() -> None:
    chain, miner_address, _ = funded_chain(blocks=1)
    assert chain.balance(miner_address) == 0
    for _ in range(100):
        chain.mine_block(miner_address)
    assert chain.balance(miner_address) == 25 * UNITS_PER_COIN


def test_pow_validation_rejects_replayed_block() -> None:
    chain, miner_address, _ = funded_chain(blocks=1)
    with pytest.raises(ValidationError):
        chain.apply_block(chain.tip)


def test_wrong_chain_id_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    alice = generate_keypair(b"alice")
    alice_address = address_from_public_key(alice.public_key, alice.algorithm_id)
    funding = chain.build_transaction(
        miner, [(alice_address, 10 * UNITS_PER_COIN)], fee=chain.minimum_fee(
            Transaction(outputs=(__import__("axiomcash.core.models", fromlist=["TxOutput"]).TxOutput(10 * UNITS_PER_COIN, alice_address),))
        )
    )
    from dataclasses import replace

    replay = replace(funding, chain_id="other-chain")
    with pytest.raises(ValidationError, match="wrong chain id"):
        chain.mine_block(miner_address, [replay])


def test_timestamp_rules() -> None:
    chain, miner_address, _ = funded_chain(blocks=3)
    with pytest.raises(ValidationError, match="timestamp must advance"):
        chain.mine_block(miner_address, timestamp=chain.tip.header.timestamp)
    with pytest.raises(ValidationError, match="timestamp too far"):
        chain.mine_block(
            miner_address,
            timestamp=chain.tip.header.timestamp + FUTURE_BLOCK_TIME_LIMIT_SECONDS + 1,
        )
    chain.mine_block(
        miner_address,
        timestamp=chain.tip.header.timestamp + FUTURE_BLOCK_TIME_LIMIT_SECONDS,
    )


def test_state_root_changes_with_state() -> None:
    chain, miner_address, miner = funded_chain(blocks=1)
    before = chain.state_root()
    chain.mine_block(miner_address)
    assert chain.state_root() != before


def test_transfer_and_double_spend_detection() -> None:
    chain, miner_address, miner = funded_chain()
    alice = generate_keypair(b"alice")
    alice_address = address_from_public_key(alice.public_key, alice.algorithm_id)
    funding = chain.build_transaction(miner, [(alice_address, 10 * UNITS_PER_COIN)], fee=1)
    with pytest.raises(ValidationError, match="fee below"):
        chain.mine_block(miner_address, [funding])
    funding = with_fee(chain, funding, miner)
    chain.mine_block(miner_address, [funding])
    for _ in range(100):
        chain.mine_block(miner_address)
    assert chain.balance(alice_address) == 10 * UNITS_PER_COIN

    bob = generate_keypair(b"bob")
    bob_address = address_from_public_key(bob.public_key, bob.algorithm_id)
    payment = chain.build_transaction(alice, [(bob_address, 3 * UNITS_PER_COIN)], fee=1)
    payment = with_fee(chain, payment, alice)
    assert chain.balance(bob_address) == 0
    chain.mine_block(miner_address, [payment])
    for _ in range(100):
        chain.mine_block(miner_address)
    assert chain.balance(bob_address) == 3 * UNITS_PER_COIN

    with pytest.raises(ValidationError):
        chain.mine_block(miner_address, [payment])


def test_invalid_signature_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    alice = generate_keypair(b"alice")
    alice_address = address_from_public_key(alice.public_key, alice.algorithm_id)
    funding = chain.build_transaction(miner, [(alice_address, 5 * UNITS_PER_COIN)], fee=1)
    funding = with_fee(chain, funding, miner)
    chain.mine_block(miner_address, [funding])

    bob = generate_keypair(b"bob")
    forged = replace(
        funding,
        inputs=(replace(funding.inputs[0], public_key=bob.public_key),),
    )
    with pytest.raises(ValidationError):
        chain.mine_block(miner_address, [forged])


def test_shielded_commitment_spend_lifecycle() -> None:
    chain, miner_address, miner = funded_chain()
    from axiomcash.core.zk import commitment_for_secret, create_spend_proof, scalar_from_bytes
    secret = scalar_from_bytes(b"secret")
    commitment = commitment_for_secret(secret)
    chain.commitments.add(commitment)
    spend_tx = chain.build_transaction(
        miner,
        [],
        shielded_spends=(
            ShieldedSpend(commitment, b"\x00" * 32, b"", value=2),
        ),
        fee=1,
        allow_negative_change=True,
    )
    from axiomcash.core.chain import _spend_message
    proof_nullifier = __import__("axiomcash.core.zk", fromlist=["nullifier_for_secret"]).nullifier_for_secret(secret)
    context = canonical_json({'chain_id': spend_tx.chain_id, 'txid': spend_tx.txid, 'value': 2, 'nullifier': proof_nullifier.hex(), 'commitment': commitment.hex()})
    unsigned = replace(spend_tx, inputs=())
    context = canonical_json({'chain_id': unsigned.chain_id, 'txid': unsigned.core_txid, 'value': 2, 'nullifier': proof_nullifier.hex(), 'commitment': commitment.hex()})
    proof = create_spend_proof(secret, context)
    spend_tx = replace(
        spend_tx,
        shielded_spends=(ShieldedSpend(commitment, proof[1], proof[2], value=2),),
    )
    chain.mine_block(miner_address, [spend_tx])
    assert commitment not in chain.commitments
    assert proof[1] in chain.nullifiers


def test_contract_vm_deterministic_execution() -> None:
    chain, miner_address, miner = funded_chain()
    chain.contracts["counter"] = ContractState(
        code=bytes([0x01, 0x00, 0x00, 0x00, 0x07, 0x01, 0x00, 0x00, 0x00, 0x05, 0x02]),
        storage={"initial": 1},
    )
    call = ContractCall(contract="counter", method="increment", gas_limit=100_000)
    tx = chain.build_transaction(miner, [], fee=1, contract_call=call)
    tx = with_fee(chain, tx, miner)
    chain.mine_block(miner_address, [tx])
    assert chain.contracts["counter"].storage["increment"] == 12
    assert chain.contracts["counter"].storage["initial"] == 1


def _mined_header(chain: Blockchain, transactions: list[Transaction], timestamp: int | None = None) -> BlockHeader:
    height = chain.height + 1
    block_time = timestamp or chain.tip.header.timestamp + TARGET_BLOCK_TIME_SECONDS
    merkle = merkle_root([tx.txid.encode() for tx in transactions]).hex()
    bits = chain.next_difficulty_bits(block_time)
    nonce = 0
    while nonce < 2_000_000:
        header = BlockHeader(
            version=1,
            height=height,
            previous_hash=chain.tip.hash,
            merkle_root=merkle,
            timestamp=block_time,
            difficulty_bits=bits,
            nonce=nonce,
        )
        if chain.meets_target(header.hash, bits):
            return header
        nonce += 1
    raise AssertionError("test header not mined")


def test_duplicate_transaction_id_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    reward = _coinbase_for_test(block_subsidy(chain.height + 1), miner_address, chain.height + 1)
    block = Block(
        header=_mined_header(chain, [reward, reward]),
        transactions=(reward, reward),
    )
    before = chain.state_root()
    with pytest.raises(ValidationError, match="duplicate transaction id"):
        chain.apply_block(block)
    assert chain.state_root() == before


def test_duplicate_coinbase_rejected() -> None:
    chain, miner_address, miner = funded_chain(blocks=1)
    previous_coinbase = chain.blocks[-1].transactions[0]
    chain.coinbase_txids.add(previous_coinbase.txid)
    reward = previous_coinbase
    block = Block(
        header=_mined_header(chain, [reward]),
        transactions=(reward,),
    )
    before = chain.state_root()
    with pytest.raises(ValidationError, match="duplicate coinbase"):
        chain.apply_block(block)
    assert chain.state_root() == before


def test_large_transaction_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    huge = replace(
        Transaction(outputs=(TxOutput(1, miner_address),)),
        contract_call=ContractCall("x", "y", b"a" * 80_000, gas_limit=0),
    )
    with pytest.raises(ValidationError, match="transaction too large"):
        chain.validate_transaction(huge, chain.height + 1, is_coinbase=True)


def test_contract_gas_limit_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    tx = Transaction(
        contract_call=ContractCall("x", "y", gas_limit=MAX_CONTRACT_GAS + 1)
    )
    with pytest.raises(ValidationError, match="contract gas limit too high"):
        chain.validate_transaction(tx, chain.height + 1, is_coinbase=True)


def test_difficulty_mismatch_rejected() -> None:
    chain, miner_address, miner = funded_chain()
    reward = _coinbase_for_test(block_subsidy(chain.height + 1), miner_address, chain.height + 1)
    header = replace(_mined_header(chain, [reward]), difficulty_bits=chain.difficulty_bits + 1)
    nonce = 0
    while nonce < 2_000_000:
        candidate = replace(header, nonce=nonce)
        if chain.meets_target(candidate.hash, chain.difficulty_bits + 1):
            header = candidate
            break
        nonce += 1
    else:
        raise AssertionError("test header not mined at higher difficulty")
    block = Block(header=header, transactions=(reward,))
    before = chain.state_root()
    with pytest.raises(ValidationError, match="difficulty bits mismatch"):
        chain.apply_block(block)
    assert chain.state_root() == before


def test_failed_block_application_is_atomic() -> None:
    chain, miner_address, miner = funded_chain()
    alice = generate_keypair(b"atomic-alice")
    alice_address = address_from_public_key(alice.public_key, alice.algorithm_id)
    funding = chain.build_transaction(
        miner, [(alice_address, 10 * UNITS_PER_COIN)], fee=1
    )
    funding = with_fee(chain, funding, miner)
    chain.mine_block(miner_address, [funding])

    for _ in range(COINBASE_MATURITY):
        chain.mine_block(miner_address)

    bob = generate_keypair(b"atomic-bob")
    bob_address = address_from_public_key(bob.public_key, bob.algorithm_id)
    payment = chain.build_transaction(
        alice, [(bob_address, 3 * UNITS_PER_COIN)], fee=1
    )
    payment = with_fee(chain, payment, alice)
    reward = _coinbase_for_test(block_subsidy(chain.height + 1), miner_address, chain.height + 1)
    invalid_payment = replace(payment, fee=payment.fee + 1)
    block = Block(
        header=_mined_header(chain, [reward, invalid_payment]),
        transactions=(reward, invalid_payment),
    )
    before = chain.state_root()
    with pytest.raises(ValidationError):
        chain.apply_block(block)
    assert chain.state_root() == before
    assert bob_address not in {output.address for output in chain.utxos.values()}
