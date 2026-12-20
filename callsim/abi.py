"""Just enough ABI encoding for a scenario: four argument types, and a signature parser."""

from __future__ import annotations

import re
from typing import List, Sequence

from .keccak import keccak256

SUPPORTED = {"uint256", "address", "bool", "bytes32"}

SIGNATURE = re.compile(r"^(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\((?P<args>[^()]*)\)$")


class AbiError(Exception):
    """The signature or an argument cannot be encoded."""


def parse_signature(signature: str) -> tuple:
    match = SIGNATURE.match(signature.strip())
    if not match:
        raise AbiError(
            f"{signature!r} is not a function signature. Write it the way Solidity does, "
            f"for example withdraw(uint256) or transfer(address,uint256)."
        )
    args = [part.strip() for part in match.group("args").split(",") if part.strip()]
    unsupported = [kind for kind in args if kind not in SUPPORTED]
    if unsupported:
        raise AbiError(
            f"this tool encodes only {', '.join(sorted(SUPPORTED))}; it cannot encode "
            f"{', '.join(sorted(set(unsupported)))}. Encode that call yourself and pass it as --data."
        )
    return match.group("name"), args


def selector_of(signature: str) -> str:
    return "0x" + keccak256(signature.strip().encode()).hex()[:8]


def _word_uint(value: int) -> str:
    if value < 0:
        raise AbiError("uint256 cannot encode a negative number")
    if value >= 2 ** 256:
        raise AbiError("that number does not fit in uint256")
    return format(value, "064x")


def _word_address(value: str) -> str:
    clean = value[2:] if value.startswith("0x") else value
    if len(clean) != 40:
        raise AbiError(f"{value!r} is not an address: an address is 20 bytes, 40 hex characters")
    try:
        int(clean, 16)
    except ValueError:
        raise AbiError(f"{value!r} is not an address: it contains characters that are not hex") from None
    return clean.lower().rjust(64, "0")


def encode_argument(kind: str, value) -> str:
    if kind == "uint256":
        try:
            number = int(str(value), 0)
        except ValueError:
            raise AbiError(f"{value!r} is not a uint256: write it as a decimal number") from None
        return _word_uint(number)
    if kind == "address":
        return _word_address(str(value))
    if kind == "bool":
        if isinstance(value, bool):
            return _word_uint(int(value))
        text = str(value).strip().lower()
        if text not in ("true", "false"):
            raise AbiError(f"{value!r} is not a bool; use true or false")
        return _word_uint(1 if text == "true" else 0)
    if kind == "bytes32":
        clean = str(value)
        clean = clean[2:] if clean.startswith("0x") else clean
        if len(clean) > 64:
            raise AbiError("bytes32 holds 32 bytes, and that value is longer")
        return clean.ljust(64, "0")
    raise AbiError(f"{kind} is not a type this tool encodes")


def encode_call(signature: str, arguments: Sequence) -> str:
    _, kinds = parse_signature(signature)
    if len(arguments) != len(kinds):
        raise AbiError(
            f"{signature} takes {len(kinds)} argument(s) and the scenario gave {len(arguments)}"
        )
    words: List[str] = [encode_argument(kind, value) for kind, value in zip(kinds, arguments)]
    return selector_of(signature) + "".join(words)
