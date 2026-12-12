package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"sort"
)

type Genesis struct {
	Hash           string `json:"hash"`
	StateRoot      string `json:"state_root"`
	DifficultyBits int    `json:"difficulty_bits"`
}

type GenesisSet struct {
	Bits4 Genesis `json:"bits4"`
	Bits6 Genesis `json:"bits6"`
}

type Block struct {
	Height         int      `json:"height"`
	Timestamp      int64    `json:"timestamp"`
	DifficultyBits int      `json:"difficulty_bits"`
	Nonce          int      `json:"nonce"`
	PreviousHash   string   `json:"previous_hash"`
	MerkleRoot     string   `json:"merkle_root"`
	HeaderHash     string   `json:"header_hash"`
	Txids          []string `json:"txids"`
	CoinbaseReward int64    `json:"coinbase_reward"`
	StateRoot      string   `json:"state_root"`
	Issuance       int64    `json:"issuance"`
}

type Vectors struct {
	Kind         string     `json:"kind"`
	ChainID      string     `json:"chain_id"`
	MinerAddress string     `json:"miner_address"`
	Genesis      GenesisSet `json:"genesis"`
	Blocks       []Block    `json:"blocks"`
	TipHash      string     `json:"tip_hash"`
	TipStateRoot string     `json:"tip_state_root"`
	Issuance     int64      `json:"issuance"`
}

func canonical(v any) string {
	b, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	return string(b)
}

func sha256Hex(parts ...[]byte) string {
	h := sha256.New()
	for _, part := range parts {
		h.Write(part)
	}
	return hex.EncodeToString(h.Sum(nil))
}

type UTXO struct {
	Txid     string `json:"txid"`
	Index    int    `json:"index"`
	Value    int64  `json:"value"`
	Address  string `json:"address"`
	Created  int    `json:"created_height"`
}

func meetsTarget(hashHex string, bits int) bool {
	raw, err := hex.DecodeString(hashHex)
	if err != nil {
		return false
	}
	full := bits / 8
	remainder := bits % 8
	for i := 0; i < full; i++ {
		if raw[i] != 0 {
			return false
		}
	}
	if remainder == 0 {
		return true
	}
	prefix := byte(0xff << (8 - remainder))
	return raw[full]&prefix == 0
}

func verify(v *Vectors) ([]string, error) {
	mismatches := []string{}
	if v.Kind != "axiomcash.consensus.vectors.v2" {
		return nil, fmt.Errorf("unsupported vector kind")
	}
	previous := v.Genesis.Bits4.Hash
	issuance := int64(0)
	utxos := []UTXO{}
	stateRoot := ""

	for _, expected := range v.Blocks {
		txPayload := canonical(map[string]any{
			"version": 2, "chain_id": v.ChainID, "nonce": 0, "lock_time": 0,
			"coinbase_height": expected.Height,
			"outputs": []map[string]any{{
				"value": expected.CoinbaseReward, "address": v.MinerAddress,
				"created_height": expected.Height, "nonce": 0,
			}},
			"shielded_outputs": []any{}, "fee": 0,
		})
		txid := sha256Hex([]byte("axiomcash:transaction:v2"), []byte(txPayload))
		if len(expected.Txids) == 0 || txid != expected.Txids[0] {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:txid", expected.Height))
		}
		merkle := sha256Hex([]byte("axiomcash:tx:v1"), []byte(txid))
		if merkle != expected.MerkleRoot {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:merkle", expected.Height))
		}
		header := canonical(map[string]any{
			"version": 1, "height": expected.Height, "previous_hash": previous,
			"merkle_root": merkle, "timestamp": expected.Timestamp,
			"difficulty_bits": expected.DifficultyBits, "nonce": expected.Nonce,
		})
		headerHash := sha256Hex([]byte("axiomcash:block:header"), []byte(header))
		if headerHash != expected.HeaderHash {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:header", expected.Height))
		}
		if !meetsTarget(headerHash, expected.DifficultyBits) {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:pow", expected.Height))
		}
		if expected.PreviousHash != previous {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:previous", expected.Height))
		}

		utxos = append(utxos, UTXO{txid, 0, expected.CoinbaseReward, v.MinerAddress, expected.Height})
		issuance += expected.CoinbaseReward
		sort.Slice(utxos, func(i, j int) bool {
			if utxos[i].Txid != utxos[j].Txid {
				return utxos[i].Txid < utxos[j].Txid
			}
			return utxos[i].Index < utxos[j].Index
		})
		txids := []string{}
		for _, utxo := range utxos {
			txids = append(txids, utxo.Txid)
		}
		sort.Strings(txids)
		state := canonical(map[string]any{
			"utxos": utxos, "nullifiers": []any{}, "commitments": []any{},
			"spent_txids": []any{}, "coinbase_txids": txids, "contracts": map[string]any{},
		})
		stateRoot = sha256Hex([]byte(state))
		if stateRoot != expected.StateRoot {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:state_root", expected.Height))
		}
		if issuance != expected.Issuance {
			mismatches = append(mismatches, fmt.Sprintf("height-%d:issuance", expected.Height))
		}
		previous = headerHash
	}
	if previous != v.TipHash {
		mismatches = append(mismatches, "tip_hash")
	}
	if issuance != v.Issuance {
		mismatches = append(mismatches, "final_issuance")
	}
	if stateRoot != v.TipStateRoot {
		mismatches = append(mismatches, "tip_state_root")
	}
	return mismatches, nil
}

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: axc-go-node <vectors.json>")
		os.Exit(2)
	}
	data, err := os.ReadFile(os.Args[1])
	if err != nil {
		panic(err)
	}
	var vectors Vectors
	if err := json.Unmarshal(data, &vectors); err != nil {
		panic(err)
	}
	mismatches, err := verify(&vectors)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	result := map[string]any{"client": "axiomcash-go-node", "supported": len(mismatches) == 0, "mismatches": mismatches}
	out, _ := json.Marshal(result)
	fmt.Println(string(out))
	if len(mismatches) > 0 {
		os.Exit(1)
	}
}

func init() {
	if !meetsTarget("f06e94be1a0c3f882b291cf8b7ae7a65b4fee8f88b54b7b3aac993f244c6f93e", 4) {
		panic("target helper failed")
	}
}
