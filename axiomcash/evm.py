"""Minimal EVM-compatible bytecode interpreter for prototype contract calls.

Supports a deterministic subset commonly used by compatibility tests:
PUSH1..PUSH32, STOP, ADD, MUL, SUB, POP, DUP1..DUP16, SWAP1..SWAP16,
SLOAD, SSTORE, SHA3, CALLER, CALLVALUE, NUMBER, TIMESTAMP, GAS, RETURN, REVERT.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .core.crypto import hash_256


class EVMError(Exception):
    pass


@dataclass
class EVMResult:
    success: bool
    return_data: bytes
    gas_used: int
    storage: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, object]:
        return {
            "success": self.success,
            "return_data": self.return_data.hex(),
            "gas_used": self.gas_used,
            "storage": self.storage,
        }


class EVM:
    BASE_GAS = 21_000

    def execute(
        self,
        code: bytes,
        caller: str,
        value: int,
        block_number: int,
        timestamp: int,
        storage: dict[str, int] | None = None,
        gas_limit: int = 100_000,
    ) -> EVMResult:
        if gas_limit < self.BASE_GAS:
            return EVMResult(False, b"intrinsic-gas", gas_limit)
        gas = self.BASE_GAS
        stack: list[int] = []
        memory = bytearray()
        state = dict(storage or {})
        pointer = 0

        def consume(amount: int) -> None:
            nonlocal gas
            gas += amount
            if gas > gas_limit:
                raise EVMError("out-of-gas")

        def pop() -> int:
            if not stack:
                raise EVMError("stack-underflow")
            return stack.pop()

        try:
            while pointer < len(code):
                opcode = code[pointer]
                pointer += 1
                consume(3 if opcode != 0x00 else 0)
                if opcode == 0x00:
                    break
                if 0x60 <= opcode <= 0x7F:
                    width = opcode - 0x5F
                    data = code[pointer : pointer + width]
                    if len(data) != width:
                        raise EVMError("truncated-push")
                    stack.append(int.from_bytes(data, "big"))
                    pointer += width
                elif opcode == 0x01:
                    left, right = pop(), pop()
                    stack.append((left + right) % (1 << 256))
                    consume(2)
                elif opcode == 0x02:
                    left, right = pop(), pop()
                    stack.append((left * right) % (1 << 256))
                    consume(4)
                elif opcode == 0x03:
                    left, right = pop(), pop()
                    stack.append((left - right) % (1 << 256))
                    consume(2)
                elif opcode == 0x50:
                    pop()
                elif 0x80 <= opcode <= 0x8F:
                    depth = opcode - 0x7F
                    if len(stack) < depth:
                        raise EVMError("stack-underflow")
                    stack.append(stack[-depth])
                elif 0x90 <= opcode <= 0x9F:
                    depth = opcode - 0x8F
                    if len(stack) < depth + 1:
                        raise EVMError("stack-underflow")
                    stack[-1], stack[-depth - 1] = stack[-depth - 1], stack[-1]
                    consume(2)
                elif opcode == 0x54:
                    key = str(pop())
                    stack.append(state.get(key, 0))
                    consume(20)
                elif opcode == 0x55:
                    key, value = pop(), pop()
                    state[str(key)] = value
                    consume(100)
                elif opcode == 0x20:
                    offset, length = pop(), pop()
                    if offset < 0 or length < 0:
                        raise EVMError("invalid memory range")
                    if length > 1_000_000:
                        raise EVMError("memory limit exceeded")
                    if offset + length > len(memory):
                        memory.extend(bytes(offset + length - len(memory)))
                    digest = hash_256(bytes(memory[offset : offset + length]))
                    stack.append(int.from_bytes(digest, "big"))
                    consume(30 + 6 * length)
                elif opcode == 0x33:
                    stack.append(int.from_bytes(caller.encode(), "big") % (1 << 256))
                elif opcode == 0x34:
                    stack.append(value)
                elif opcode == 0x43:
                    stack.append(block_number)
                elif opcode == 0x42:
                    stack.append(timestamp)
                elif opcode == 0x5A:
                    stack.append(gas_limit - gas)
                elif opcode == 0xF3:
                    offset, length = pop(), pop()
                    if offset + length > len(memory):
                        raise EVMError("memory-out-of-bounds")
                    return EVMResult(True, bytes(memory[offset : offset + length]), gas, state)
                elif opcode == 0xFD:
                    offset, length = pop(), pop()
                    return EVMResult(False, bytes(memory[offset : offset + length]), gas, state)
                elif 0x51 <= opcode <= 0x5F:
                    raise EVMError(f"unsupported memory opcode {opcode:#x}")
                else:
                    raise EVMError(f"unsupported opcode {opcode:#x}")
        except EVMError as exc:
            return EVMResult(False, str(exc).encode(), gas, state)
        return EVMResult(True, b"", gas, state)


def solidity_keccak_signature(function_signature: str) -> bytes:
    return hash_256(function_signature.encode())[:4]


def encode_uint(value: int) -> bytes:
    return value.to_bytes(32, "big", signed=False)
