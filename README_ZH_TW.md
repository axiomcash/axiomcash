# AxiomCash (AXC)

语言 / Language: [简体中文](README.md) | [English](README_EN.md) | 繁體中文 | [日本語](README_JA.md) | [한국어](README_KO.md)

AxiomCash 是一份區塊鏈設計規格與可運行核心原型。目標是研究如何將 BTC 的 PoW 發行、ETH 的智慧合約、ZEC 的零知識隱私，以及後量子密碼學組合到同一條鏈上。

> 目前倉庫是研究與原型實作，不是可投入生產的主網客戶端。

官方倉庫：<https://github.com/axiomcash/axiomcash>

## 內容

- `SPEC.md`：技術規格、共識、發行、隱私、合約與安全目標。
- `axiomcash/`：Python 核心原型。
- `tests/`：原型測試。
- `pyproject.toml`：專案設定。

## 原型功能

- 1050 萬 AXC 硬上限、25 AXC 初始獎勵、每 210000 區塊減半。
- 雜湊鏈區塊、PoW 挖礦、難度調整與 UTXO 雙花檢查。
- 使用 `pqcrypto` 的真實後量子簽章：預設 `ML-DSA-65`（FIPS 204），並支援 `ML-DSA-44`、`ML-DSA-87` 與 `SLH-DSA-SHA2-128s`（FIPS 205）。
- `axc1pq` 位址前綴，由抗量子公鑰雜湊產生並包含演算法版本。
- Merkle root、區塊驗證、交易簽章驗證與雙花檢查。
- 屏蔽交易模型：commitment、nullifier 與 value conservation。
- 智慧合約模型：確定位元組碼執行與狀態快照。
- 演算法版本欄位支援未來平滑升級。

## 快速開始

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python main.py
```

## 挖礦

原型可以在本機挖礦，但不是正式礦池或公開主網挖礦。

```bash
python -m axiomcash.cli wallet-create --path wallet.json --password your-password
python -m axiomcash.cli wallet-show --path wallet.json --password your-password
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 5
```

## 區塊瀏覽器

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 127.0.0.1 --port 8000
```

開啟 <http://127.0.0.1:8000/>。

## 服務與測試網入口

```bash
python -m axiomcash.cli rpc-server --db testnet-node.sqlite3 --address axc1pqYOUR_ADDRESS --host 127.0.0.1 --port 18332 --token change-me
python -m axiomcash.cli stratum-server --db testnet-node.sqlite3 --address axc1pqPOOL_ADDRESS --host 0.0.0.0 --port 3333 --password miner-password
python -m axiomcash.cli p2p-server --db testnet-node.sqlite3 --host 0.0.0.0 --port 9333 --testnet
```

公網 testnet 部署說明請見 `TESTNET_DEPLOYMENT.md`。

## 警告

請勿將此原型用於真實資金。正式實作仍需密碼學稽核、共識形式化驗證、長期測試網、多客戶端實作與漏洞賞金計畫。

測試基線：目前原型測試共 64 項，均通過。
