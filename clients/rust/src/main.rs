use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{env, fs, process};

#[derive(Debug, Deserialize)]
struct Genesis {
    hash: String,
    #[allow(dead_code)]
    state_root: String,
    #[allow(dead_code)]
    difficulty_bits: u32,
}

#[derive(Debug, Deserialize)]
struct GenesisSet {
    bits4: Genesis,
}

#[derive(Debug, Deserialize)]
struct Block {
    height: u64,
    timestamp: u64,
    difficulty_bits: u32,
    nonce: u64,
    previous_hash: String,
    merkle_root: String,
    header_hash: String,
    txids: Vec<String>,
    coinbase_reward: u64,
    state_root: String,
    issuance: u64,
}

#[derive(Debug, Deserialize)]
struct Vectors {
    kind: String,
    chain_id: String,
    miner_address: String,
    genesis: GenesisSet,
    blocks: Vec<Block>,
    tip_hash: String,
    tip_state_root: String,
    issuance: u64,
}

fn canonical(value: &Value) -> String {
    fn encode(value: &Value, out: &mut String) {
        match value {
            Value::Null => out.push_str("null"),
            Value::Bool(v) => out.push_str(if *v { "true" } else { "false" }),
            Value::Number(v) => out.push_str(v.to_string().as_str()),
            Value::String(v) => out.push_str(&serde_json::to_string(v).unwrap()),
            Value::Array(items) => {
                out.push('[');
                for (index, item) in items.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    encode(item, out);
                }
                out.push(']');
            }
            Value::Object(map) => {
                out.push('{');
                let mut keys: Vec<&String> = map.keys().collect();
                keys.sort();
                for (index, key) in keys.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    out.push_str(&serde_json::to_string(key).unwrap());
                    out.push(':');
                    encode(&map[*key], out);
                }
                out.push('}');
            }
        }
    }
    let mut out = String::new();
    encode(value, &mut out);
    out
}

fn sha256_hex(parts: &[&[u8]]) -> String {
    let mut hasher = Sha256::new();
    for part in parts {
        hasher.update(part);
    }
    hex::encode(hasher.finalize())
}

fn meets_target(hash_hex: &str, bits: u32) -> bool {
    let raw = match hex::decode(hash_hex) {
        Ok(value) => value,
        Err(_) => return false,
    };
    let full = (bits / 8) as usize;
    let remainder = bits % 8;
    if raw.len() < full + usize::from(remainder > 0) {
        return false;
    }
    if raw[..full].iter().any(|byte| *byte != 0) {
        return false;
    }
    if remainder == 0 {
        return true;
    }
    let prefix = 0xffu8 << (8 - remainder);
    raw[full] & prefix == 0
}

fn verify(v: &Vectors) -> Vec<String> {
    let mut mismatches = Vec::new();
    if v.kind != "axiomcash.consensus.vectors.v2" {
        mismatches.push("unsupported vector kind".to_string());
        return mismatches;
    }
    let mut previous = v.genesis.bits4.hash.clone();
    let mut issuance = 0u64;
    let mut utxos: Vec<(String, u64, String, u64)> = Vec::new();
    let mut state_root = String::new();

    for expected in &v.blocks {
        let tx_payload = canonical(&json!({
            "version": 2,
            "chain_id": v.chain_id,
            "nonce": 0,
            "lock_time": 0,
            "coinbase_height": expected.height,
            "outputs": [{
                "value": expected.coinbase_reward,
                "address": v.miner_address,
                "created_height": expected.height,
                "nonce": 0
            }],
            "shielded_outputs": [],
            "fee": 0
        }));
        let txid = sha256_hex(&[b"axiomcash:transaction:v2", tx_payload.as_bytes()]);
        if expected.txids.first().map(String::as_str) != Some(txid.as_str()) {
            mismatches.push(format!("height-{}:txid", expected.height));
        }
        let merkle = sha256_hex(&[b"axiomcash:tx:v1", txid.as_bytes()]);
        if merkle != expected.merkle_root {
            mismatches.push(format!("height-{}:merkle", expected.height));
        }
        let header = canonical(&json!({
            "version": 1,
            "height": expected.height,
            "previous_hash": previous,
            "merkle_root": merkle,
            "timestamp": expected.timestamp,
            "difficulty_bits": expected.difficulty_bits,
            "nonce": expected.nonce
        }));
        let header_hash = sha256_hex(&[b"axiomcash:block:header", header.as_bytes()]);
        if header_hash != expected.header_hash {
            mismatches.push(format!("height-{}:header", expected.height));
        }
        if !meets_target(&header_hash, expected.difficulty_bits) {
            mismatches.push(format!("height-{}:pow", expected.height));
        }
        if expected.previous_hash != previous {
            mismatches.push(format!("height-{}:previous", expected.height));
        }

        utxos.push((txid.clone(), 0, v.miner_address.clone(), expected.height));
        utxos.sort();
        issuance += expected.coinbase_reward;
        let mut coinbase_txids: Vec<String> = utxos.iter().map(|item| item.0.clone()).collect();
        coinbase_txids.sort();
        let utxo_values: Vec<Value> = utxos
            .iter()
            .map(|(txid, index, address, created)| {
                json!([txid, index, expected.coinbase_reward, address, created])
            })
            .collect();
        let state = canonical(&json!({
            "utxos": utxo_values,
            "nullifiers": [],
            "commitments": [],
            "spent_txids": [],
            "coinbase_txids": coinbase_txids,
            "contracts": {}
        }));
        state_root = sha256_hex(&[state.as_bytes()]);
        if state_root != expected.state_root {
            mismatches.push(format!("height-{}:state_root", expected.height));
        }
        if issuance != expected.issuance {
            mismatches.push(format!("height-{}:issuance", expected.height));
        }
        previous = header_hash;
    }
    if previous != v.tip_hash {
        mismatches.push("tip_hash".to_string());
    }
    if issuance != v.issuance {
        mismatches.push("final_issuance".to_string());
    }
    if state_root != v.tip_state_root {
        mismatches.push("tip_state_root".to_string());
    }
    mismatches
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: axc-rust-node <vectors.json>");
        process::exit(2);
    }
    let data = fs::read_to_string(&args[1]).expect("read vectors");
    let vectors: Vectors = serde_json::from_str(&data).expect("parse vectors");
    let mismatches = verify(&vectors);
    let result = json!({
        "client": "axiomcash-rust-node",
        "supported": mismatches.is_empty(),
        "mismatches": mismatches,
    });
    println!("{}", canonical(&result));
    if !mismatches.is_empty() {
        process::exit(1);
    }
}
