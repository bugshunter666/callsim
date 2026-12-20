"""The scenario file: the steps to run and the state to watch."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


class ScenarioError(Exception):
    """The scenario cannot be read or does not make sense."""


@dataclass
class Step:
    sender: str
    to: str
    signature: str
    arguments: List[Any] = field(default_factory=list)
    value: int = 0
    label: Optional[str] = None
    data: Optional[str] = None

    def describe(self) -> str:
        if self.data and not self.signature:
            return f"raw calldata {self.data[:10]}..."
        return self.signature


@dataclass
class Watch:
    balances: List[str] = field(default_factory=list)
    slots: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class Scenario:
    steps: List[Step]
    watch: Watch


def _address(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.startswith("0x") or len(value) != 42:
        raise ScenarioError(f"{where} must be a 0x address of 20 bytes, and it is {value!r}")
    return value


def load(path: Path) -> Scenario:
    try:
        payload = json.loads(path.read_text())
    except OSError as exc:
        raise ScenarioError(f"cannot read {path}: {exc}") from exc
    except ValueError as exc:
        raise ScenarioError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ScenarioError(f"{path} must contain a JSON object")

    raw_steps = payload.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ScenarioError(
            f"{path} has no steps. A scenario is an object with a steps array, and each step "
            f"needs from, to and either sig or data."
        )

    steps: List[Step] = []
    for index, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            raise ScenarioError(f"step {index} must be an object")
        signature = raw.get("sig") or ""
        data = raw.get("data")
        if not signature and not data:
            raise ScenarioError(f"step {index} needs a sig such as withdraw(uint256), or raw data")
        steps.append(Step(
            sender=_address(raw.get("from"), f"step {index} from"),
            to=_address(raw.get("to"), f"step {index} to"),
            signature=signature,
            arguments=list(raw.get("args") or []),
            value=int(str(raw.get("value") or 0), 0),
            label=raw.get("label"),
            data=data,
        ))

    raw_watch = payload.get("watch") or {}
    balances = raw_watch.get("balances") or []
    slots = raw_watch.get("slots") or []
    if not isinstance(balances, list) or not isinstance(slots, list):
        raise ScenarioError("watch.balances and watch.slots must be arrays")
    watch = Watch(
        balances=[_address(address, "a watched balance") for address in balances],
        slots=[{"address": _address(entry.get("address"), "a watched slot"),
                "slot": str(entry.get("slot"))} for entry in slots if isinstance(entry, dict)],
    )
    return Scenario(steps=steps, watch=watch)
