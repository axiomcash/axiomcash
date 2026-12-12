# AxiomCash (AXC)

语言 / Language: [简体中文](README.md) | [English](README_EN.md) | [繁體中文](README_ZH_TW.md) | [日本語](README_JA.md) | 한국어

AxiomCash는 블록체인 설계 명세이자 실행 가능한 코어 프로토타입입니다. BTC 스타일 PoW 발행, ETH 스타일 스마트 컨트랙트, ZEC 스타일 영지식 프라이버시, 양자내성 암호를 하나의 체인에서 결합하는 연구를 목표로 합니다.

> 이 저장소는 연구용 프로토타입이며 상용 메인넷 클라이언트가 아닙니다.

공식 저장소：<https://github.com/axiomcash/axiomcash>

## 내용

- `SPEC.md`：기술 명세, 합의, 발행, 프라이버시, 컨트랙트, 보안 목표。
- `axiomcash/`：Python 코어 프로토타입。
- `tests/`：프로토타입 테스트。
- `pyproject.toml`：프로젝트 설정。

## 프로토타입 기능

- 최대 1,050만 AXC, 초기 보상 25 AXC, 210,000블록마다 반감。
- 해시 체인, PoW 마이닝, 난이도 조정, UTXO 이중 지불 검사。
- `pqcrypto` 기반 실제 양자내성 서명。기본값은 `ML-DSA-65`，`ML-DSA-44`、`ML-DSA-87`、`SLH-DSA-SHA2-128s` 지원。
- `axc1pq` 주소 접두사。양자내성 공개키 해시에서 생성되며 알고리즘 정보를 포함。
- Merkle root, 블록 검증, 트랜잭션 서명 검증, 이중 지불 검사。
- 실드 트랜잭션 모델 데모。
- 스마트 컨트랙트 모델 데모。
- 알고리즘 버전 필드를 통한 점진적 업그레이드 지원。

## 프로토타입 한계

- PoW는 SHA-256이며 memory-hard 또는 양자내성 알고리즘이 아닙니다。
- 실드 스pend는 Schnorr 지식 증명을 사용하지만 금액은 공개됩니다。
- P2P는 프로토타입이며 상용 NAT、eclipse 방어、대역폭 관리가 없습니다。
- 마이닝 풀은 프로토타입이며 상용 감사、온체인 정산、DoS 방어、운영 백오피스가 없습니다。
- `ML-KEM-768` 및 `STARK-FRI-128pq`는 알고리즘 ID 예약 상태입니다。
- EVM 호환 계층、BFT 최종성、공개 P2P、성숙한 풀 운영은 미구현입니다。
- 현재 보안 수준이 BTC、ETH、ZEC보다 높다고 주장할 수 없습니다。

## 빠른 시작

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
pytest -q
python -m axiomcash.cli demo
python main.py
```

## 마이닝

로컬 마이닝은 가능하지만 상용 풀 또는 공개 메인넷 마이닝이 아닙니다。

```bash
python -m axiomcash.cli wallet-create --path wallet.json --password your-password
python -m axiomcash.cli wallet-show --path wallet.json --password your-password
python -m axiomcash.cli mine --db axiomcash-node.sqlite3 --address axc1pq... --blocks 5
```

## 블록 탐색기

```bash
python -m axiomcash.cli explorer --db axiomcash-node.sqlite3 --host 127.0.0.1 --port 8000
```

<http://127.0.0.1:8000/> 접속。

## 서비스 및 테스트넷 진입점

```bash
python -m axiomcash.cli rpc-server --db testnet-node.sqlite3 --address axc1pqYOUR_ADDRESS --host 127.0.0.1 --port 18332 --token change-me
python -m axiomcash.cli stratum-server --db testnet-node.sqlite3 --address axc1pqPOOL_ADDRESS --host 0.0.0.0 --port 3333 --password miner-password
python -m axiomcash.cli p2p-server --db testnet-node.sqlite3 --host 0.0.0.0 --port 9333 --testnet
```

공개 테스트넷 배포 절차는 `TESTNET_DEPLOYMENT.md`를 참조하십시오。

## 경고

실제 자금에 사용하지 마십시오。상용 구현에는 암호 감사、합의 형식 검증、장기 테스트넷、독립 클라이언트 구현、버그 바운티가 필요합니다。

테스트 기준: 현재 프로토타입 테스트 64개가 모두 통과합니다.
