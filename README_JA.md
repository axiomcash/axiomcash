# AxiomCash (AXC)

语言 / Language: [简体中文](README.md) | [English](README_EN.md) | [繁體中文](README_ZH_TW.md) | 日本語 | [한국어](README_KO.md)

AxiomCash は、暗号通貨の設計仕様と実行可能なコアプロトタイプです。BTC 型 PoW 発行、ETH 型スマートコントラクト、ZEC 型ゼロ知識プライバシー、ポスト量子暗号を単一チェーン上で組み合わせる研究を目的としています。

> このリポジトリは研究用プロトタイプであり、本番運用可能なメインネットクライアントではありません。

公式リポジトリ：<https://github.com/axiomcash/axiomcash>

## 内容

- `SPEC.md`：技術仕様、コンセンサス、発行、プライバシー、コントラクト、セキュリティ目標。
- `axiomcash/`：Python コアプロトタイプ。
- `tests/`：プロトタイプテスト。
- `pyproject.toml`：プロジェクト設定。

## プロトタイプ機能

- 上限 1,050 万 AXC、初期報酬 25 AXC、210,000 ブロックごとに半減。
- ハッシュチェーン、PoW マイニング、難易度調整、UTXO 二重支出チェック。
- `pqcrypto` による実際のポスト量子署名。既定は `ML-DSA-65`、他に `ML-DSA-44`、`ML-DSA-87`、`SLH-DSA-SHA2-128s` をサポート。
- `axc1pq` アドレス_prefix。ポスト量子公開鍵ハッシュから生成し、アルゴリズム情報を含む。
- Merkle ルート、ブロック検証、トランザクション署名検証、二重支出チェック。
- シールドトランザクションモデルのデモ。
- スマートコントラクトモデルのデモ。
- アルゴリズムバージョンによる段階的アップグレード対応。

## プロトタイプの制限

- PoW は SHA-256 であり、memory-hard でも抗量子でもない。
- シールド支出は Schnorr 知識証明を使用するが、金額は公開のまま。
- P2P はプロトタイプであり、本番級 NAT、eclipse 防御、帯域制御は含まない。
- マイニングプールはプロトタイプであり、本番監査、オンチェーン決済、DoS 防御、運用后台は含まない。
- `ML-KEM-768` と `STARK-FRI-128pq` は ID 予留のみ。
- EVM 互換レイヤー、BFT 最終性、公開 P2P、成熟したプール運用は未実装。
- 本プロトタイプの安全性は BTC、ETH、ZEC より高いと主張できない。

## クイックスタート

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python -m axiomcash.cli demo
python main.py
```

## マイニング

ローカルマイニングは可能ですが、本番プールや公開メインネットマイニングではありません。

```bash
python -m axiomcash.cli wallet-create --path wallet.json --password your-password
python -m axiomcash.cli wallet-show --path wallet.json --password your-password
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 5
```

## ブロックエクスプローラー

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 127.0.0.1 --port 8000
```

<http://127.0.0.1:8000/> を開く。

## サービスとテストネット入口

```bash
python -m axiomcash.cli rpc-server --db testnet-node.sqlite3 --address axc1pqYOUR_ADDRESS --host 127.0.0.1 --port 18332 --token change-me
python -m axiomcash.cli stratum-server --db testnet-node.sqlite3 --address axc1pqPOOL_ADDRESS --host 0.0.0.0 --port 3333 --password miner-password
python -m axiomcash.cli p2p-server --db testnet-node.sqlite3 --host 0.0.0.0 --port 9333 --testnet
```

公開テストネットの展開手順は `TESTNET_DEPLOYMENT.md` を参照。

## 警告

実際の資金に使用しないでください。本番実装には暗号監査、コンセンサス形式検証、長期テストネット、複数独立クライアント、バグバウンティが必要です。

テスト基線：現在のプロトタイプテストは 64 件すべて通過しています。
