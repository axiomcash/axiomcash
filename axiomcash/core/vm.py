"""Tiny deterministic contract VM for the prototype.

This is intentionally not EVM-compatible. It demonstrates that contract
execution can be modeled as a pure state transition in AxiomCash.
"""

from __future__ import annotations

from dataclasses import dataclass

from .crypto import DOMAIN_CONTRACT, hash_256
from .models import ContractCall, ContractState


@dataclass(frozen=True)
class ExecutionResult:
    success: bool
    state: ContractState
    return_value: bytes
    gas_used: int


class ContractVM:
    OP_SET = 0x01
    OP_ADD = 0x02
    OP_HASH = 0x03
    BASE_GAS = 1000

    def execute(self, state: ContractState, call: ContractCall) -> ExecutionResult:
        if call.gas_limit < self.BASE_GAS:
            return ExecutionResult(False, state, b"out-of-gas", call.gas_limit)

        code = state.code
        gas = self.BASE_GAS
        stack: list[int] = []
        storage = dict(state.storage)
        pointer = 0

        while pointer < len(code):
            opcode = code[pointer]
            pointer += 1
            gas += 1
            if gas > call.gas_limit:
                return ExecutionResult(False, state, b"out-of-gas", gas)

            if opcode == self.OP_SET:
                if pointer + 4 > len(code):
                    return ExecutionResult(False, state, b"bad-code", gas)
                value = int.from_bytes(code[pointer : pointer + 4], "big")
                pointer += 4
                stack.append(value)
            elif opcode == self.OP_ADD:
                if len(stack) < 2:
                    return ExecutionResult(False, state, b"stack-underflow", gas)
                stack.append(stack.pop() + stack.pop())
            elif opcode == self.OP_HASH:
                if not stack:
                    return ExecutionResult(False, state, b"stack-underflow", gas)
                stack.append(int.from_bytes(hash_256(DOMAIN_CONTRACT, stack.pop()), "big"))
            else:
                return ExecutionResult(False, state, b"unknown-opcode", gas)

        if not stack:
            return ExecutionResult(False, state, b"empty-stack", gas)

        storage[call.method] = stack[-1]
        new_state = ContractState(code=code, storage=storage, nonce=state.nonce + 1)
        return ExecutionResult(
            True,
            new_state,
            stack[-1].to_bytes(32, "big", signed=False),
            gas,
        )
