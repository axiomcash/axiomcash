"""Static contract risk analysis and economic policy guards."""

from __future__ import annotations

from dataclasses import dataclass, field


HIGH_RISK_OPCODES = {0xF1, 0xF2, 0xF4, 0xFA, 0xFF}
STORAGE_WRITE = 0x55
CALL_VALUE = 0x34
SELFDESTRUCT = 0xFF


@dataclass
class ContractRiskReport:
    size: int
    high_risk_opcodes: list[str] = field(default_factory=list)
    storage_writes: int = 0
    uses_call_value: bool = False
    score: int = 0

    def to_json(self) -> dict[str, object]:
        return {
            "size": self.size,
            "high_risk_opcodes": self.high_risk_opcodes,
            "storage_writes": self.storage_writes,
            "uses_call_value": self.uses_call_value,
            "score": self.score,
        }


def analyze_contract(code: bytes) -> ContractRiskReport:
    report = ContractRiskReport(size=len(code))
    position = 0
    while position < len(code):
        opcode = code[position]
        position += 1
        if opcode in HIGH_RISK_OPCODES:
            report.high_risk_opcodes.append(hex(opcode))
        if opcode == STORAGE_WRITE:
            report.storage_writes += 1
        if opcode == CALL_VALUE:
            report.uses_call_value = True
        if 0x60 <= opcode <= 0x7F:
            position += opcode - 0x5F
    report.score = (
        len(report.high_risk_opcodes) * 5
        + min(report.storage_writes, 20)
        + (2 if report.uses_call_value else 0)
    )
    return report


@dataclass(frozen=True)
class EconomicPolicy:
    max_value_per_call: int = 10**18
    max_storage_writes: int = 64
    max_risk_score: int = 20
    max_code_size: int = 24_576

    def accepts(self, code: bytes, call_value: int) -> tuple[bool, str]:
        if len(code) > self.max_code_size:
            return False, "code-too-large"
        if call_value < 0 or call_value > self.max_value_per_call:
            return False, "value-out-of-policy"
        report = analyze_contract(code)
        if report.storage_writes > self.max_storage_writes:
            return False, "too-many-storage-writes"
        if report.score > self.max_risk_score:
            return False, "high-risk-contract"
        return True, "ok"
