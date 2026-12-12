# AxiomCash: A Research Blueprint for a Post-Quantum Value Network

**Version:** 0.1  
**Status:** Research whitepaper and prototype specification  
**Ticker:** AXC  
**Repository state:** Python research prototype, not a production network

> AxiomCash is a research project. Its current codebase is not a production mainnet client and must not be used to secure real funds. Claims of production security, privacy, or quantum resistance require audits, formal verification, long-running public testnets, and multiple independent implementations.

## Abstract

AxiomCash explores whether a single-layer blockchain can combine the monetary properties of Bitcoin, the deterministic contract model of Ethereum, the shielded-payment model of Zcash, and post-quantum transaction authentication. The prototype uses a UTXO ledger, proof-of-work block production, a fixed supply schedule, post-quantum signatures, shielded-note state transitions, and a small deterministic contract virtual machine.

The design does not claim that these properties are already production-grade. Instead, it defines a concrete research path: preserve Bitcoin's auditable scarcity and censorship-resistance model, add Ethereum-style deterministic state transitions, add Zcash-inspired privacy primitives, and migrate transaction authentication to post-quantum signatures before large-scale quantum computers threaten classical elliptic-curve signatures.

## 1. Motivation

Bitcoin established a robust model for decentralized digital scarcity: proof of work, UTXO-based accounting, a fixed issuance schedule, and a conservative scripting system. Ethereum generalized blockchain state transitions but introduced a larger attack surface through complex smart contracts and gas economics. Zcash demonstrated practical shielded payments using zero-knowledge proofs. Quantum-resistant ledgers such as QRL show that hash-based signatures can provide an alternative to classical public-key cryptography.

AxiomCash is motivated by three questions:

1. Can a chain retain Bitcoin-like monetary simplicity while supporting deterministic contracts and shielded state?
2. Can transaction authentication be post-quantum by default without making the protocol model opaque?
3. Can resource limits and atomic state transitions be built into the prototype early enough to study denial-of-service resistance?

The current answer is a research prototype, not a final network design.

## 2. Design Principles

### 2.1 Scarcity before programmability

The issuance schedule is explicit and capped. The prototype hard-caps supply at 10,500,000 AXC, starts at 25 AXC per block, halves every 210,000 blocks, and does not pre-allocate genesis balances.

### 2.2 Minimal but expressive state

The prototype maintains four primary state classes:

- transparent UTXOs;
- shielded-note commitments;
- spent nullifiers;
- deterministic contract state.

This keeps the ledger model easier to reason about than a fully general world-state blockchain while allowing transactions to contain multiple state-transition types.

### 2.3 Post-quantum authentication by default

The default transaction signature algorithm is ML-DSA-65. The prototype also supports ML-DSA-44, ML-DSA-87, and SLH-DSA-SHA2-128s through the `pqcrypto` package. Addresses bind an algorithm identifier to a public-key hash and include a checksum.

### 2.4 Honest prototype boundaries

Shielded proofs, peer-to-peer networking, mempool handling, persistence, wallets, mining pools, and finality are incomplete or absent. The whitepaper separates what is implemented from what is only a design target.

## 3. Reference Systems and Borrowed Mechanisms

AxiomCash studies mechanisms from several established systems.

| System | Borrowed idea | Prototype treatment |
| --- | --- | --- |
| Bitcoin | Proof of work, UTXO model, fixed supply, coinbase maturity, median-time-past, block resource bounds | Implemented in simplified form with SHA-256 nonce search, 100-block maturity, MTP checks, and explicit block limits |
| Ethereum | Deterministic contract execution, gas metering, atomic state transition | Implemented as a small non-EVM bytecode VM with gas accounting and transactional block application |
| Zcash | Shielded commitments, nullifiers, value-conservation checks | Implemented as a placeholder state-transition model, not as a real zero-knowledge proving system |
| QRL | Post-quantum authentication, coinbase binding to block context | Addressed through PQ signatures, height-bound coinbase, transaction hash uniqueness, and algorithm-tagged addresses |

These references do not imply compatibility with Bitcoin, Ethereum, Zcash, or QRL. AxiomCash is an independent experimental protocol.

## 4. Monetary Policy

### 4.1 Supply

- Unit: `1 AXC = 1,000,000,000` base units.
- Maximum supply: 10,500,000 AXC.
- Initial block subsidy: 25 AXC.
- Halving interval: 210,000 blocks.
- Genesis allocation: none.
- Coinbase maturity: 100 blocks.

For block height `h`, the prototype subsidy is:

```text
era = floor(h / 210000)
subsidy(h) = 0                         if era >= 32
subsidy(h) = 25 * 10^9 // 2^era        otherwise
```

All newly issued value enters circulation through valid block rewards. Coinbase outputs cannot be spent until 100 confirmations.

## 5. Ledger Model

AxiomCash uses a hybrid state model.

### 5.1 Transparent UTXOs

A transparent output is identified by an outpoint, defined by a transaction ID and output index. A transaction consumes existing outpoints and creates new outputs. The prototype rejects unknown outpoints, immature coinbase outputs, duplicate inputs, invalid signatures, and value imbalance.

### 5.2 Shielded notes

The shielded model maintains:

- commitments representing unspent notes;
- nullifiers representing spent notes;
- value fields used for prototype conservation checks.

The current proof object is a placeholder. It is not a zero-knowledge proof and does not hide amounts or the transaction graph.

### 5.3 Contract state

Contracts are stored as deterministic bytecode plus key-value storage. The prototype VM supports a small instruction set:

- `0x01`: push a 4-byte big-endian integer;
- `0x02`: add the top two stack values;
- `0x03`: hash the top stack value with domain separation.

This VM is intentionally non-EVM-compatible. It exists to model deterministic execution and gas accounting.

## 6. Addresses and Signatures

### 6.1 Address format

The prototype address format is:

```text
axc1pq || algorithm_id || 20-byte public-key hash || 4-byte checksum
```

The body is a one-byte algorithm identifier followed by a 20-byte hash of the algorithm ID and public key. A 4-byte domain-separated checksum detects transcription errors. Address validation rejects unsupported algorithms and invalid checksums.

### 6.2 Signature algorithms

| Algorithm | ID | Status |
| --- | ---: | --- |
| ML-DSA-44 | `0x01` | Supported |
| ML-DSA-65 | `0x02` | Default |
| ML-DSA-87 | `0x03` | Supported |
| SLH-DSA-SHA2-128s | `0x04` | Supported, high security |
| ML-KEM-768 | `0x11` | Reserved; not integrated |
| STARK-FRI-128pq | `0x21` | Reserved; not integrated |

Signatures cover a canonical transaction-spend message containing the chain ID, nonce, spent outpoint, referenced output, transparent outputs, shielded-output commitments, and contract-call fields. Signatures are domain-separated to prevent cross-protocol reuse.

Signature cost is included in transaction weight. This prevents larger post-quantum signatures from being treated as economically identical to smaller classical signatures.

## 7. Consensus and Block Validation

### 7.1 Proof of work

The prototype uses SHA-256 over a serialized block header and searches for a nonce satisfying a leading-zero difficulty target. This is an educational proof-of-work model. It is not memory-hard, not ASIC-resistant by design, and not quantum-resistant as a mining algorithm.

### 7.2 Difficulty adjustment

Difficulty is checked against the expected value at the current height. The target block time is 600 seconds, with adjustment every 2,016 blocks. The prototype clamps the adjustment factor and uses a bounded shift to avoid abrupt changes.

### 7.3 Time validation

A valid block timestamp must:

1. be greater than the previous block timestamp;
2. not exceed the previous timestamp plus the future-time limit;
3. be greater than the median time past.

### 7.4 Header checks

Block application explicitly validates:

- block version;
- block height;
- previous block hash;
- timestamp;
- expected difficulty bits;
- proof-of-work target;
- transaction Merkle root.

## 8. Resource Limits and DoS Resistance

The prototype includes explicit consensus limits inspired by Bitcoin, Ethereum, and Zcash:

| Limit | Value |
| --- | ---: |
| Maximum block weight bytes | 2,000,000 |
| Maximum transactions per block | 4,000 |
| Maximum transaction bytes | 60,000 |
| Maximum signature operations per block | 16,000 |
| Maximum contract gas per transaction | 16,777,216 |
| Maximum contract gas per block | 268,435,456 |
| Future block time limit | 600 seconds |

Additional rejection rules include:

- duplicate transaction IDs within a block;
- duplicate input outpoints within a block;
- reuse of a coinbase transaction ID;
- reused shielded nullifiers;
- unknown shielded commitments;
- invalid or duplicate shielded commitments;
- invalid signature lengths;
- negative fees or outputs;
- fee below the size-and-signature-weighted minimum;
- contract gas limits above the protocol maximum.

## 9. Atomic State Transition

`apply_block` uses a full state snapshot before validation and execution. If any validation rule, resource check, signature check, or state transition raises an error, the chain restores the snapshot. This ensures a failed block cannot leave partially applied UTXOs, nullifiers, commitments, contracts, minted supply, or block-history state.

The prototype test suite includes an atomicity test that submits a block containing an invalid transaction and verifies that the state root and UTXO set remain unchanged.

## 10. Transaction Lifecycle

A transparent transaction follows this lifecycle:

1. Construct outputs and optional shielded/contract fields.
2. Select mature UTXOs sufficient to cover outputs and fee.
3. Build an unsigned canonical message.
4. Sign each spent outpoint with the address-authorized post-quantum key.
5. Broadcast or submit to a block template.
6. Validate version, chain ID, resource use, signature, maturity, value conservation, nullifiers, commitments, and contract gas.
7. Apply atomically when included in a valid block.

A coinbase transaction is special:

- it must be the first transaction in a block;
- it must contain one null outpoint input;
- it must have one output;
- its coinbase height must match the block height;
- its reward must equal the subsidy allowed at that height and remaining supply;
- its transaction ID must never have appeared as a coinbase before.

## 11. Security Status and Threat Mitigations

The repository includes several prototype production-shaped modules: amount commitments and a FRI-style range gadget, a BFT finality gadget, local P2P full sync, peer identity and scoring, NAT/eclipse helpers, Stratum-like shares, worker accounting, PPS/PPLNS ledger settlement, a tamper-evident audit log, on-chain payout instructions, validator governance, slashing, interop vectors, and an EVM-subset interpreter.

This revision adds concrete mitigations for the previously listed threat gaps:

| Threat | Implemented mitigation | Remaining limitation |
| --- | --- | --- |
| 51% / majority-hashrate attacks | `pow_security.py`: conflicting-tip monitoring, lost-work estimation, weak-subjectivity checkpoints, and a SHAKE memory-hard PoW candidate. | A real majority attacker can still reorganize unfinalized blocks. Economic cost and social coordination remain necessary. |
| Internet eclipse and routing attacks | `network_defense.py`: ASN/address/transport diversity checks, anchor peers, and transport-fingerprint pinning. | ISP-level or state-level routing attacks and global partitions cannot be eliminated in software. |
| Quantum speedup against SHA-256 | Grover speedup estimation plus a SHAKE memory-hard PoW candidate. | Quantum search cannot be fully prevented by parameter tweaks; production PoW needs hardware economics analysis. |
| Side channels and implementation leaks | `secure_crypto.py`: constant-time comparison, key commitments, key import/export, and best-effort secret wiping. | Python cannot guarantee constant-time behavior; HSMs and audited native crypto are required for real funds. |
| Malicious pool operator | `pool_integrity.py`: signed pool statements, Merkle payout proofs, worker receipts, and dispute evidence. | Refusal to pay and operator exit require legal, reputational, insurance, and on-chain penalty mechanisms. |
| Validator collusion and long-range attacks | `validator_security.py`: double-vote detection, weak-subjectivity checkpoints, and long-range reorg rejection. | Historical-key collusion requires stake, slashing execution, exit queues, and social checkpoints. |
| Contract bugs and economic attacks | `contract_security.py`: static risk analysis, code-size/storage-write/value/policy limits. | No static analyzer can prove general contract safety; audits, formal verification, and insurance remain necessary. |
| Unsound STARK parameters | FRI challenges are now bound to indexed roots; query counts are bounded; `fri_soundness_estimate()` reports estimated soundness bits. | This is not an audited STARK parameter set or formal soundness proof. |
| Cross-client consensus divergence | `consensus_harness.py`: deterministic consensus vectors, state roots, issuance, and result comparison. | Added an independent Node.js vector client, a Python CoreClient facade, Go/Rust independent full-node validators, block-level consensus vectors, and a release gate; long testnets and cross-client fuzzing are still required. |

A targeted audit found no hardcoded backdoor, private-key upload path, remote-control hook, dynamic eval/exec, shell injection, or weak hash usage. It fixed concrete issues including share nonce bounds, EVM memory bounds, audit MAC storage, proof query bounds, slash parameter validation, and negative payout fees. Run `python -m axiomcash.cli threat-demo` for a consolidated demonstration.

This is not a security certification. The prototype remains unsuitable for real funds and requires third-party review, formal parameter selection, adversarial testing, and long-running public operation.

## 12. Production Roadmap

1. **Independent clients**: implement Rust/Go/Java clients maintained by separate teams and run cross-client consensus tests.
2. **Audited STARKs**: replace the FRI-shaped prototype with audited parameters and a production proving/verification stack.
3. **Full EVM**: complete opcode coverage, gas alignment, EIP compatibility, and conformance vectors.
4. **Production pools**: secure worker-payment binding, audit-key rotation, payout insurance, DoS controls, and operational compliance.
5. **On-chain governance**: validator entry/exit queues, slashing execution, upgrade activation, emergency controls, and formal voting rules.
6. **Public networking**: NAT traversal, eclipse-resistant peer selection, bandwidth governance, stress tests, and long-running telemetry.
7. **Assurance**: property-based testing, fuzzing, formal verification, third-party audits, and a funded bug bounty program.

## 13. Reproducibility

The current prototype can be exercised locally:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python -m axiomcash.cli demo
```

The demo prints post-quantum `axc1pq` addresses, AXC balances, a contract execution result, shielded state counters, and final minted supply. The test suite covers issuance, maturity, post-quantum signatures, timestamp rules, double-spend detection, invalid signatures, shielded lifecycle, deterministic contracts, resource limits, duplicate IDs, difficulty mismatch, atomic block application, P2P full sync, pool shares, finality certificates, settlement, monitoring, governance, EVM compatibility, interop vectors, amount commitments, and the security regressions listed above.

## 14. Conclusion

AxiomCash is a compact research blueprint for combining scarce issuance, post-quantum authentication, UTXO accounting, shielded state, and deterministic contracts in one chain. The prototype deliberately includes conservative resource limits, strict transaction validation, and atomic block application so that future network work starts from a safer state-transition core.

The project remains experimental. Its value today is as a readable, testable, and auditable research artifact that can guide a future production design. Any claim that AxiomCash replaces Bitcoin or exceeds the security of established networks would be premature without production engineering, independent review, and long-term adversarial operation.
