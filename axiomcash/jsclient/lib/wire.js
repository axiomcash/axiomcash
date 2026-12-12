'use strict';

const { createHash } = require('node:crypto');

const DOMAIN_TX = Buffer.from('axiomcash:transaction:v2', 'utf8');
const DOMAIN_HEADER = Buffer.from('axiomcash:block:header', 'utf8');
const DOMAIN_MERKLE_LEAF = Buffer.from('axiomcash:tx:v1', 'utf8');
const DOMAIN_MERKLE_NODE = Buffer.from('axiomcash:merkle:node', 'utf8');
const GENESIS_HASH = 'fa60b3d125a8bdbc52341547d17abe81d5c84442bbd152233eade84dc1757aa0';
const GENESIS_STATE_ROOT = '82c59e1a16bafc250041235698d37fe830fcaecd7bbb1462c2b8f07df898b3cd';

function sha256(...parts) {
  const hasher = createHash('sha256');
  for (const part of parts) {
    if (Buffer.isBuffer(part)) hasher.update(part);
    else if (typeof part === 'number') {
      const value = BigInt.asUintN(64, BigInt(part));
      const buffer = Buffer.alloc(8);
      buffer.writeBigUInt64BE(value);
      hasher.update(buffer);
    } else hasher.update(Buffer.from(String(part), 'utf8'));
  }
  return hasher.digest();
}

function canonicalJson(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(',')}}`;
}

function txid(tx) {
  const core = {
    version: tx.version,
    chain_id: tx.chain_id,
    nonce: tx.nonce,
    lock_time: tx.lock_time,
    coinbase_height: tx.coinbase_height,
    outputs: tx.outputs.map((item) => ({
      value: item.value,
      address: item.address,
      created_height: item.created_height,
      nonce: item.nonce,
    })),
    shielded_outputs: (tx.shielded_outputs || []).map((item) => canonicalJson({
      commitment: item.commitment,
      encrypted_note: item.encrypted_note,
      kem_ciphertext: item.kem_ciphertext || '',
    })),
    fee: tx.fee,
  };
  return sha256(DOMAIN_TX, Buffer.from(canonicalJson(core), 'utf8')).toString('hex');
}

function txSerialize(tx) {
  return Buffer.from(canonicalJson({
    version: tx.version,
    chain_id: tx.chain_id,
    nonce: tx.nonce,
    lock_time: tx.lock_time,
    coinbase_height: tx.coinbase_height,
    inputs: (tx.inputs || []).map((item) => ({
      outpoint: { txid: item.outpoint.txid, index: item.outpoint.index },
      public_key: item.public_key,
      signature: item.signature,
      algorithm_id: item.algorithm_id,
    })),
    outputs: tx.outputs.map((item) => ({
      value: item.value,
      address: item.address,
      created_height: item.created_height,
      nonce: item.nonce,
    })),
    shielded_spends: (tx.shielded_spends || []).map((item) => ({
      commitment: item.commitment,
      nullifier: item.nullifier,
      proof: item.proof,
      value: item.value,
    })),
    shielded_outputs: (tx.shielded_outputs || []).map((item) => [
      item.commitment,
      item.encrypted_note,
      item.kem_ciphertext || '',
    ]),
    contract_call: tx.contract_call || null,
    fee: tx.fee,
  }), 'utf8');
}

function headerHash(header) {
  const canonical = canonicalJson({
    version: header.version,
    height: header.height,
    previous_hash: header.previous_hash,
    merkle_root: header.merkle_root,
    timestamp: header.timestamp,
    difficulty_bits: header.difficulty_bits,
    nonce: header.nonce,
  });
  return sha256(DOMAIN_HEADER, Buffer.from(canonical, 'utf8')).toString('hex');
}

function merkleRoot(leaves) {
  if (!leaves.length) return sha256(DOMAIN_MERKLE_LEAF, Buffer.from('', 'utf8')).toString('hex');
  let level = leaves.map((leaf) => sha256(DOMAIN_MERKLE_LEAF, Buffer.from(leaf, 'utf8')));
  while (level.length > 1) {
    const next = [];
    for (let index = 0; index < level.length; index += 2) {
      const left = level[index];
      const right = index + 1 < level.length ? level[index + 1] : left;
      next.push(sha256(DOMAIN_MERKLE_NODE, left, right));
    }
    level = next;
  }
  return level[0].toString('hex');
}

function coinbaseTx(reward, address, height) {
  return {
    _kind: 'axiomcash.transaction.v1',
    inputs: [{ outpoint: { txid: '00'.repeat(32), index: 0xffffffff }, public_key: '', signature: '', algorithm_id: 0 }],
    outputs: [{ value: reward, address, created_height: height, nonce: 0 }],
    shielded_spends: [],
    shielded_outputs: [],
    contract_call: null,
    fee: 0,
    version: 2,
    chain_id: 'axiomcash-mainnet-prototype-v1',
    nonce: 0,
    lock_time: 0,
    coinbase_height: height,
  };
}

function blockSubsidy(height) {
  const initial = 25 * 1_000_000_000;
  const era = Math.floor(height / 210000);
  if (era >= 32) return 0;
  return Math.floor(initial / (2 ** era));
}

function meetsTarget(hashHex, bits) {
  if (!Number.isInteger(bits) || bits < 0 || bits > 256) return false;
  const raw = Buffer.from(hashHex, 'hex');
  const full = Math.floor(bits / 8);
  const remainder = bits % 8;
  const prefix = Buffer.concat([Buffer.alloc(full), remainder ? Buffer.from([(0xff << (8 - remainder)) & 0xff]) : Buffer.alloc(0)]);
  return raw.subarray(0, prefix.length).compare(prefix) <= 0;
}

function mineHeader({ height, previousHash, merkleRoot: root, timestamp, bits, startNonce = 0, maxNonce = 100000 }) {
  for (let nonce = startNonce; nonce < maxNonce; nonce += 1) {
    const header = { version: 1, height, previous_hash: previousHash, merkle_root: root, timestamp, difficulty_bits: bits, nonce };
    const hash = headerHash(header);
    if (meetsTarget(hash, bits)) return { header, hash };
  }
  throw new Error('no valid nonce found');
}

function genesisStateRoot() {
  return GENESIS_STATE_ROOT;
}

function verifyBlockVectors(payload) {
  const mismatches = [];
  if (payload.kind !== 'axiomcash.consensus.vectors.v2') return { supported: false, mismatches: ['unsupported vector kind'] };
  let previous = payload.genesis && payload.genesis.bits4 && payload.genesis.bits4.hash;
  let issuance = 0;
  const utxos = [];
  let stateRoot = '';
  for (const expected of payload.blocks || []) {
    const txPayload = canonicalJson({
      version: 2,
      chain_id: payload.chain_id,
      nonce: 0,
      lock_time: 0,
      coinbase_height: expected.height,
      outputs: [{ value: expected.coinbase_reward, address: payload.miner_address, created_height: expected.height, nonce: 0 }],
      shielded_outputs: [],
      fee: 0,
    });
    const txid = sha256(DOMAIN_TX, Buffer.from(txPayload, 'utf8')).toString('hex');
    if (txid !== expected.txids[0]) mismatches.push('height-' + expected.height + ':txid');
    const merkle = sha256(DOMAIN_MERKLE_LEAF, Buffer.from(txid, 'utf8')).toString('hex');
    if (merkle !== expected.merkle_root) mismatches.push('height-' + expected.height + ':merkle');
    const header = canonicalJson({
      version: 1,
      height: expected.height,
      previous_hash: previous,
      merkle_root: merkle,
      timestamp: expected.timestamp,
      difficulty_bits: expected.difficulty_bits,
      nonce: expected.nonce,
    });
    const headerHash = sha256(DOMAIN_HEADER, Buffer.from(header, 'utf8')).toString('hex');
    if (headerHash !== expected.header_hash) mismatches.push('height-' + expected.height + ':header');
    if (!meetsTarget(headerHash, expected.difficulty_bits)) mismatches.push('height-' + expected.height + ':pow');
    previous = headerHash;
    utxos.push([txid, 0, expected.coinbase_reward, payload.miner_address, expected.height]);
    issuance += expected.coinbase_reward;
    const state = canonicalJson({
      utxos: utxos.slice().sort((a, b) => a[0].localeCompare(b[0]) || a[1] - b[1]),
      nullifiers: [], commitments: [], spent_txids: [],
      coinbase_txids: utxos.map((item) => item[0]).sort(),
      contracts: {},
    });
    stateRoot = sha256(Buffer.from(state, 'utf8')).toString('hex');
    if (stateRoot !== expected.state_root) mismatches.push('height-' + expected.height + ':state_root');
  }
  if (previous !== payload.tip_hash) mismatches.push('tip_hash');
  if (issuance !== payload.issuance) mismatches.push('final_issuance');
  if (stateRoot !== payload.tip_state_root) mismatches.push('tip_state_root');
  return { supported: mismatches.length === 0, mismatches };
}

module.exports = {
  canonicalJson,
  coinbaseTx,
  genesisStateRoot,
  headerHash,
  merkleRoot,
  meetsTarget,
  mineHeader,
  sha256,
  txSerialize,
  verifyBlockVectors,
  txid,
  GENESIS_HASH,
  DOMAIN_TX,
};
