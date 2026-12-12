# AxiomCash Public Testnet Deployment (Prototype)

This document describes how to run the AxiomCash prototype as a public-style testnet. It is **not production mainnet**: the consensus, P2P security, accounting, and payout layers are still prototypes. Never use real funds.

## Testnet profile

The built-in testnet profile (`axiomcash.testnet.PROFILE`) uses:

- Chain ID: `axiomcash-testnet-v1`
- Difficulty bits: `12`
- P2P: `0.0.0.0:9333`
- JSON-RPC: `127.0.0.1:18332`
- Explorer: `0.0.0.0:8000`

All nodes participating in the testnet must use the same chain ID, genesis rules, and consensus constants.

## 1. Start a testnet P2P node

Use a dedicated SQLite database:

```bash
python -m axiomcash.cli p2p-server \
  --db testnet-node.sqlite3 \
  --host 0.0.0.0 \
  --port 9333 \
  --testnet
```

To join an existing node, pass one or more seed peers:

```bash
python -m axiomcash.cli p2p-server \
  --db testnet-node.sqlite3 \
  --host 0.0.0.0 \
  --port 9334 \
  --seed seed1.example.com:9333 \
  --seed seed2.example.com:9333 \
  --testnet
```

The daemon periodically calls `sync_from_peers()` and accepts inbound blocks and transactions.

## 2. Start the JSON-RPC endpoint

```bash
python -m axiomcash.cli rpc-server \
  --db testnet-node.sqlite3 \
  --address axc1pqYOUR_PAYOUT_ADDRESS \
  --host 127.0.0.1 \
  --port 18332 \
  --token change-me
```

Example call:

```bash
curl -u :change-me -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"getblockchaininfo","params":[]}' \
  http://127.0.0.1:18332/
```

Available methods:

- `getblockchaininfo`
- `getblocktemplate`
- `submitblock`
- `sendrawtransaction`
- `getrawtransaction`
- `getblock`
- `getbalance`

`submitblock` accepts the serialized block JSON object returned by the explorer API.

## 3. Start a Stratum mining service

```bash
python -m axiomcash.cli stratum-server \
  --db testnet-node.sqlite3 \
  --address axc1pqPOOL_PAYOUT_ADDRESS \
  --host 0.0.0.0 \
  --port 3333 \
  --password miner-password
```

The service supports JSON-lines Stratum-style messages:

- `mining.subscribe`
- `mining.authorize`
- `mining.notify`
- `mining.set_difficulty`
- `mining.submit`

This is a functional prototype protocol, not full Stratum v1 wire compatibility. A production deployment requires strict framing, extranonce management, variable difficulty, TLS, stale-share accounting, and DDoS protections.

## 4. Start the explorer

```bash
python -m axiomcash.cli explorer \
  --db testnet-node.sqlite3 \
  --host 0.0.0.0 \
  --port 8000
```

Open `http://<server-ip>:8000/`.

## 5. Accounting and payouts

Default accounting is in-memory. For production-style deployments, inject adapters from `axiomcash.accounting`:

- `PostgresAccounts` stores share and balance rows in PostgreSQL.
- `RedisJobCache` stores short-lived job/cache state in Redis.
- `PayoutService` enforces a hot/cold workflow:
  1. `request()` creates `pending_approval`.
  2. `approve()` moves the payout to `approved`.
  3. `broadcast()` debits the worker and marks the payout `broadcast`.

The hot wallet pays rewards; the cold wallet stores the reserve. External operators must wire these adapters into their own service process; driver packages (`psycopg`/`redis`) are intentionally optional.

## 6. Recommended public testnet topology

```text
seed-1: P2P + explorer
seed-2: P2P + explorer
pool-1: P2P + RPC + Stratum + explorer
faucet: RPC + wallet
monitor: explorer /api/health + /api/metrics
```

Before calling the testnet public:

1. Publish the chain ID, genesis parameters, and consensus vectors.
2. Publish seed node hostnames and ports.
3. Run at least two independent P2P nodes.
4. Run the explorer and a faucet.
5. Run a Stratum pool and verify reward flow end to end.
6. Monitor health and metrics endpoints.

## Security warning

This deployment is for testnet research only. Do not expose RPC with a weak token. Do not put wallet keys on public hosts. Do not use the in-memory accounting or payout placeholders with real value.
