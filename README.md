# AxiomCash (AXC)

语言 / Language: 简体中文 | [English](README_EN.md) | [繁體中文](README_ZH_TW.md) | [日本語](README_JA.md) | [한국어](README_KO.md)

AxiomCash 是一份区块链设计规格与可运行核心原型。目标是研究如何把 BTC 的 PoW 发行、ETH 的智能合约、ZEC 的零知识隐私，以及后量子密码学组合到一条链上。

> 当前仓库是研究和原型实现，不是可投入生产的主网客户端。

官方仓库：<https://github.com/axiomcash/axiomcash>

## 内容

- `SPEC.md`：技术规格、共识、发行、隐私、合约与安全目标。
- `axiomcash/`：Python 核心原型。
- `tests/`：原型测试。
- `pyproject.toml`：项目配置。

## 原型功能

- 1050 万 AXC 硬上限，25 AXC 起始奖励，210000 区块减半。
- 哈希链区块、PoW 挖掘、难度调整、UTXO 双花检查。
- 基于 `pqcrypto` 的真实后量子签名：默认 `ML-DSA-65`（FIPS 204），同时支持 `ML-DSA-44`、`ML-DSA-87` 和高安全档 `SLH-DSA-SHA2-128s`（FIPS 205）。
- `axc1pq` 地址前缀，地址由抗量子公钥哈希生成，并包含算法版本。
- Merkle 根、区块验证、交易签名验证与双花检查。
- 屏蔽交易模型演示：commitment / nullifier / value conservation。
- 智能合约模型演示：确定性字节码执行与状态快照。
- 算法版本字段支持后续平滑升级。

## 原型限制

- PoW 使用 SHA-256，不是 memory-hard 或抗量子挖矿算法。
- 屏蔽花费已使用真实 Schnorr 知识点证明（Fiat-Shamir）；金额仍公开，非 STARK 隐私电路。
- P2P 原型已包含种子发现、PeerIdentity、评分、Sybil 限制、连接上限与限流；不含生产级 NAT、eclipse 防御和带宽治理。
- 矿池原型已包含 Stratum-like share、worker 身份认证、PPS/PPLNS 结算账本和监控指标；不含生产级审计、支付链上结算、拒绝攻击防护与运营后台。
- `ML-KEM-768` 和 `STARK-FRI-128pq` 目前仍是算法 ID 预留，验证逻辑尚未接入。
- EVM 兼容层、BFT 最终性、公网 P2P 与成熟矿池运营尚未实现。
- 当前安全性不能声称高于 BTC、ETH 或 ZEC；只能说设计目标更高。

这些限制在 `SPEC.md` 第 0 节和第 10 节中有明确说明。

## 快速开始

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python -m axiomcash.cli demo
python -m axiomcash.cli p2p-demo
python -m axiomcash.cli pool-demo
python -m axiomcash.cli finality-demo
python -m axiomcash.cli settlement-demo
python -m axiomcash.cli monitor-demo
python -m axiomcash.cli p2p-security-demo
python -m axiomcash.cli interop-demo
python -m axiomcash.cli stark-demo
python -m axiomcash.cli nat-demo
python -m axiomcash.cli audit-demo
python -m axiomcash.cli governance-demo
python -m axiomcash.cli multiclient-demo
python -m axiomcash.cli evm-demo
python -m axiomcash.cli threat-demo
npm test --prefix axiomcash/jsclient
npm run verify --prefix axiomcash/jsclient
python tools/check_consensus_vectors.py
python main.py  # launch the English desktop full-node wallet
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1
```

## 警告

不要将原型用于真实资金。后量子签名来自第三方库，生产实现仍必须经过密码审计、共识形式化验证、长期测试网、多客户端实现与漏洞赏金计划。


## 节点模块

原型包含可运行的本地节点、钱包与 HTTP 浏览器模块：

- `axiomcash/node/persistence.py`：SQLite 区块、交易和链状态持久化。
- `axiomcash/node/mempool.py`：共识感知交易池，支持 txid 去重、费率排序、容量淘汰与出块后重验。
- `axiomcash/wallet.py`：加密 keystore、地址生成、余额查询和交易构建。
- `axiomcash/explorer.py`：标准库 HTTP 浏览器与 JSON API。

## 挖矿方法

当前原型**可以挖矿**，但它是本地 PoW 原型，不是生产矿池或公开主网挖矿。

### 方法一：桌面客户端挖矿

启动英文全节点钱包：

```bash
python main.py
```

流程：

1. 输入钱包密码，点击 **Create Wallet**。
2. 点击 **Backup Wallet** 备份 `wallet.dat`。
3. 点击 **Fund Wallet (101 Blocks, Prototype Faucet)** 给原型钱包注入已成熟的 coinbase 资金。
4. 之后可点击 **Mine 1 Block** 正常出块。
5. 在 **Recipient address / Amount / Fee** 填入信息后点击 **Send Payment** 转账。

Windows 安装包：

```text
dist\installer\AxiomCashCore-0.1.0-setup.exe
```

### 方法二：命令行挖矿到持久节点数据库

创建一个钱包地址用于接收 coinbase：

```bash
python -m axiomcash.cli wallet-create --path wallet.json --password your-password
python -m axiomcash.cli wallet-show --path wallet.json --password your-password
```

把输出中的 `axc1pq...` 地址用于挖矿：

```bash
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 5
```

参数说明：

- `--db`：SQLite 节点数据库路径。
- `--address`：coinbase 奖励接收地址。
- `--blocks`：本次挖出的区块数量，范围 1 到 10000。

再次挖矿会读取同一个数据库并在现有链尾继续出块：

```bash
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 1
```

### 方法三：本地演示挖矿

```bash
python -m axiomcash.cli node-demo --db axiomcash-node.sqlite3
```

该命令会创建演示钱包、生成区块、构建交易并写入数据库，仅用于验证本地节点流程。

## 区块浏览器部署

区块浏览器是标准库 HTTP 服务，读取同一个 SQLite 节点数据库。

### 本地部署

先确保已有节点数据库：

```bash
python -m axiomcash.cli node-demo --db axiomcash-node.sqlite3
```

启动浏览器：

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 127.0.0.1 --port 8000
```

打开：

```text
http://127.0.0.1:8000/
```

### 局域网部署

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 0.0.0.0 --port 8000
```

然后从局域网访问：

```text
http://<服务器IP>:8000/
```

注意：原型浏览器没有认证、TLS、限流和反向代理防护。生产部署应放在 Nginx/Caddy 之后，启用 HTTPS、访问控制与防火墙规则。

### JSON API

- `GET /api/status`：链 ID、高度、tip、供应量。
- `GET /api/blocks?limit=20`：最近区块。
- `GET /api/block/<height>`：指定高度区块。
- `GET /api/tx/<txid>`：指定交易。
- `GET /api/address/<address>`：地址余额与相关交易。
- `GET /api/metrics`：监控指标快照。
- `GET /api/health`：健康检查。

示例：

```bash
curl http://127.0.0.1:8000/api/status
curl http://127.0.0.1:8000/api/blocks?limit=5
curl http://127.0.0.1:8000/api/address/axc1pq...
```

## 服务化与测试网

现已提供可运行的服务入口：

```bash
python -m axiomcash.cli rpc-server --db testnet-node.sqlite3 --address axc1pqYOUR_ADDRESS --host 127.0.0.1 --port 18332 --token change-me
python -m axiomcash.cli stratum-server --db testnet-node.sqlite3 --address axc1pqPOOL_ADDRESS --host 0.0.0.0 --port 3333 --password miner-password
python -m axiomcash.cli p2p-server --db testnet-node.sqlite3 --host 0.0.0.0 --port 9333 --testnet
```

JSON-RPC 支持 getblocktemplate、submitblock、sendrawtransaction 等方法；Stratum 服务基于 CoreClient 模板提供挖矿任务；账务层提供 PostgreSQL/Redis 适配器与 hot/cold payout 流程。公网 testnet 部署步骤见 TESTNET_DEPLOYMENT.md。

测试基线：当前原型测试共 64 项，均通过。
