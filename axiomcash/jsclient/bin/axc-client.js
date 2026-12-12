#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const wire = require('../lib/wire.js');

function verifyBlockVectors(file) {
  const payload = JSON.parse(fs.readFileSync(file, 'utf8'));
  const report = wire.verifyBlockVectors(payload);
  console.log(JSON.stringify(report));
  if (!report.supported) process.exitCode = 1;
}

function identity() {
  return { kind: 'axiomcash.client.v1', name: 'axiomcash-js-client', version: '0.1.0' };
}

function verifyVectors(file) {
  const payload = JSON.parse(fs.readFileSync(file, 'utf8'));
  const mismatches = [];
  if (payload.kind !== 'axiomcash.interop.vectors.v1') mismatches.push('unsupported vector kind');
  const txid = wire.txid(payload.transaction);
  if (txid !== payload.transaction_id) mismatches.push('transaction id mismatch');
  if (wire.txSerialize(payload.transaction).toString('hex') !== payload.canonical_transaction_bytes) {
    mismatches.push('canonical transaction mismatch');
  }
  if (wire.headerHash(payload.header) !== payload.header_hash) mismatches.push('header hash mismatch');
  const blockRoot = wire.merkleRoot([txid]);
  if (blockRoot !== payload.header.merkle_root) mismatches.push('merkle root mismatch');
  console.log(JSON.stringify({ supported: mismatches.length === 0, mismatches }));
  if (mismatches.length) process.exitCode = 1;
}

function verifyConsensus(file) {
  const payload = JSON.parse(fs.readFileSync(file, 'utf8'));
  const mismatches = [];
  if (!Array.isArray(payload.vectors)) mismatches.push('missing vectors');
  if (payload.genesis_hash !== wire.GENESIS_HASH) mismatches.push("genesis_hash");
  if (payload.genesis_state_root !== wire.genesisStateRoot()) mismatches.push("genesis_state_root");
  console.log(JSON.stringify({ supported: mismatches.length === 0, mismatches }));
  if (mismatches.length) process.exitCode = 1;
}

function main() {
  const [command, file] = process.argv.slice(2);
  if (command === 'identity') console.log(JSON.stringify(identity()));
  else if (command === 'verify') verifyVectors(file);
  else if (command === 'verify-consensus') verifyConsensus(file);
  else if (command === 'verify-blocks') verifyBlockVectors(file);
  else {
    console.error('usage: axc-client.js identity|verify <vectors.json>|verify-consensus <vectors.json>|verify-blocks <vectors-v2.json>');
    process.exitCode = 2;
  }
}

main();
