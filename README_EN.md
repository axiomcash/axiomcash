# AxiomCash (AXC)

语言 / Language: [简体中文](README.md) | English | [繁體中文](README_ZH_TW.md) | [日本語](README_JA.md) | [한국어](README_KO.md)

AxiomCash is a blockchain design specification and runnable core prototype. The goal is to research combining Bitcoin-style PoW issuance, Ethereum-style smart contracts, Zcash-style zero-knowledge privacy, and post-quantum cryptography on one chain.

> This repository is a research prototype, not a production-ready mainnet client.

Official repository: <https://github.com/axiomcash/axiomcash>

## Contents

- `SPEC.md`: technical specification, consensus, issuance, privacy, contracts, and security goals.
- `axiomcash/`: Python core prototype.
- `tests/`: prototype tests.
- `pyproject.toml`: project configuration.

## Prototype Features

- Hard cap of 10.5 million AXC, 25 AXC initial reward, halving every 210,000 blocks.
- Hash-chain blocks, PoW mining, difficulty adjustment, and UTXO double-spend checks.
- Real post-quantum signatures via `pqcrypto`: default `ML-DSA-65` (FIPS 204), with `ML-DSA-44`, `ML-DSA-87`, and `SLH-DSA-SHA2-128s` (FIPS 205) support.
- `axc1pq` address prefix generated from post-quantum public key hashes with algorithm version.
- Merkle roots, block validation, transaction signature verification, and double-spend checks.
- Shielded transaction model: commitment, nullifier, and value conservation.
- Smart contract model: deterministic bytecode execution and state snapshots.
- Algorithm version fields support future upgrades.

## Prototype Limitations

- PoW uses SHA-256 and is not memory-hard or quantum-resistant mining.
- Shielded spends use real Schnorr knowledge proofs (Fiat-Shamir), but amounts remain public and are not a STARK privacy circuit.
- P2P includes seed discovery, PeerIdentity, scoring, Sybil limits, connection caps, and rate limits, but not production-grade NAT, eclipse defense, or bandwidth governance.
- Pool prototype includes Stratum-like shares, worker authentication, PPS/PPLNS ledgers, and metrics, but not production auditing, on-chain payout settlement, denial-of-service protection, or operations tooling.
- `ML-KEM-768` and `STARK-FRI-128pq` are reserved algorithm IDs; verification logic is not wired in yet.
- EVM compatibility, BFT finality, public P2P, and mature pool operations are not complete.
- Current security must not be claimed as higher than BTC, ETH, or ZEC; these are design goals only.

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python main.py
```

## Mining

The prototype can mine locally, but it is not production mining or public mainnet mining.

Desktop wallet:

```text
Create Wallet -> Backup Wallet -> Fund Wallet (101 Blocks, Prototype Faucet) -> Mine 1 Block
```

CLI mining:

```bash
python -m axiomcash.cli wallet-create --path wallet.json --password your-password
python -m axiomcash.cli wallet-show --path wallet.json --password your-password
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 5
```

## Explorer

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/>.

## Service and Testnet Entry Points

```bash
python -m axiomcash.cli rpc-server --db testnet-node.sqlite3 --address axc1pqYOUR_ADDRESS --host 127.0.0.1 --port 18332 --token change-me
python -m axiomcash.cli stratum-server --db testnet-node.sqlite3 --address axc1pqPOOL_ADDRESS --host 0.0.0.0 --port 3333 --password miner-password
python -m axiomcash.cli p2p-server --db testnet-node.sqlite3 --host 0.0.0.0 --port 9333 --testnet
```

See `TESTNET_DEPLOYMENT.md` for public testnet deployment instructions.

## Warning

Do not use this prototype with real funds. Production implementations require cryptographic audit, consensus formal verification, long-running testnets, multiple independent clients, and a bug bounty program.

Test baseline: 64 prototype tests pass.
