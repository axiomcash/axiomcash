# AxiomCash JavaScript Client

这是用 Node.js 独立实现的 AxiomCash 线格式与共识向量客户端，不导入 Python 包。目标类似 Bitcoin Core 的“独立参考实现”模式：同一组向量必须由不同实现得到相同哈希与状态承诺。

## 能力

- 独立 canonical JSON 编码。
- 独立交易 ID 与交易序列化计算。
- 独立区块头哈希。
- 独立 Merkle root。
- PoW target 检查。
- 验证 Python 生成的 interop vectors。
- 验证 Python 生成的 consensus vectors。

## 运行

```bash
node --test axiomcash/jsclient/test/client.test.js
node axiomcash/jsclient/bin/axc-client.js identity
python -m axiomcash.cli interop-demo --path axiomcash/jsclient/vectors/interop-vectors.json
node axiomcash/jsclient/bin/axc-client.js verify axiomcash/jsclient/vectors/interop-vectors.json
node axiomcash/jsclient/bin/axc-client.js verify-consensus axiomcash/jsclient/vectors/consensus-vectors.json
```

## 边界

当前只实现“共识向量客户端/轻客户端”层，不实现完整 UTXO 状态执行、PQ 签名验证、P2P 和挖矿。它是跨客户端一致性的第一道防线，不是完整节点。
