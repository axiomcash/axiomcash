# Independent Full Node Implementations

This directory hosts independent AxiomCash node implementations used as release gates.

- `go/`: Go validator for block-level consensus vectors.
- `rust/`: Rust validator for block-level consensus vectors.

Both implementations derive transaction IDs, Merkle roots, header hashes, PoW validity, issuance, and state roots from first principles and compare them with the canonical vector at `vectors/consensus-vectors-v2.json`.
