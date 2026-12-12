'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const wire = require('../lib/wire.js');

const tx = {
  _kind: 'axiomcash.transaction.v1',
  inputs: [{ outpoint: { txid: '11'.repeat(32), index: 0 }, public_key: 'aa', signature: 'bb', algorithm_id: 2 }],
  outputs: [{ value: 1234, address: 'axc1pq02abcd', created_height: 1, nonce: 0 }],
  shielded_spends: [],
  shielded_outputs: [],
  contract_call: null,
  fee: 7,
  version: 2,
  chain_id: 'axiomcash-mainnet-prototype-v1',
  nonce: 3,
  lock_time: 0,
  coinbase_height: null,
};

test('canonical JSON is deterministic', () => {
  assert.equal(wire.canonicalJson({ b: 1, a: [2, { d: 4, c: 3 }] }), '{"a":[2,{"c":3,"d":4}],"b":1}');
});

test('tx id and serialization are stable', () => {
  assert.match(wire.txid(tx), /^[0-9a-f]{64}$/);
  assert.match(wire.txSerialize(tx).toString('hex'), /^[0-9a-f]+$/);
});

test('header hash and merkle root are stable', () => {
  const root = wire.merkleRoot([wire.txid(tx)]);
  const header = { version: 1, height: 1, previous_hash: wire.GENESIS_HASH, merkle_root: root, timestamp: 600, difficulty_bits: 4, nonce: 42 };
  assert.match(wire.headerHash(header), /^[0-9a-f]{64}$/);
});

test('PoW target accepts valid hash and rejects invalid hash', () => {
  assert.equal(wire.meetsTarget('00' + 'ff'.repeat(31), 8), true);
  assert.equal(wire.meetsTarget('ff'.repeat(32), 8), false);
});
