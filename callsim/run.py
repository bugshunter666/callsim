"""Run the steps, then say what changed."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .abi import AbiError, encode_call
from .rpc import Reverted, Rpc, RpcError
from .scenario import Scenario, Step


class RunError(Exception):
    """The scenario could not be run at all."""


@dataclass
class StepResult:
    index: int
    label: str
    sender: str
    to: str
    description: str
    transaction_hash: Optional[str] = None
    reverted: bool = False
    reason: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "step": self.index,
            "label": self.label,
            "from": self.sender,
            "to": self.to,
            "call": self.description,
            "transaction_hash": self.transaction_hash,
            "reverted": self.reverted,
            "reason": self.reason,
        }


@dataclass
class Change:
    kind: str
    address: str
    slot: Optional[str] = None
    before: str = ""
    after: str = ""

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "address": self.address, "slot": self.slot,
            "before": self.before, "after": self.after,
        }

    def delta(self) -> Optional[int]:
        if self.kind != "balance":
            return None
        try:
            return int(self.after, 16) - int(self.before, 16)
        except ValueError:
            return None


@dataclass
class Result:
    steps: List[StepResult] = field(default_factory=list)
    changes: List[Change] = field(default_factory=list)
    start_block: int = 0
    end_block: int = 0

    @property
    def ok(self) -> bool:
        return not any(step.reverted for step in self.steps)

    def as_dict(self) -> dict:
        return {
            "start_block": self.start_block,
            "end_block": self.end_block,
            "steps": [step.as_dict() for step in self.steps],
            "changes": [change.as_dict() for change in self.changes],
            "ok": self.ok,
        }


def _calldata(step: Step) -> str:
    if step.data:
        return step.data
    try:
        return encode_call(step.signature, step.arguments)
    except AbiError as exc:
        raise RunError(f"{step.describe()}: {exc}") from exc


def _snapshot(rpc: Rpc, scenario: Scenario) -> Dict[str, str]:
    state: Dict[str, str] = {}
    for address in scenario.watch.balances:
        state[f"balance:{address.lower()}"] = hex(rpc.balance(address))
    for entry in scenario.watch.slots:
        key = f"slot:{entry['address'].lower()}:{entry['slot']}"
        state[key] = rpc.storage(entry["address"], entry["slot"])
    return state


def run(rpc: Rpc, scenario: Scenario) -> Result:
    start = rpc.block_number()
    before = _snapshot(rpc, scenario)

    result = Result(start_block=start)
    for index, step in enumerate(scenario.steps, start=1):
        description = step.describe()
        entry = StepResult(
            index=index, label=step.label or f"step {index}", sender=step.sender,
            to=step.to, description=description,
        )
        data = _calldata(step)
        # Ask the node what would happen before sending: a node accepts a transaction
        # that reverts, mines it, and charges for it, so the receipt alone is too late
        # to say why.
        try:
            rpc.call(step.to, data, step.sender, step.value)
        except Reverted as exc:
            entry.reverted = True
            entry.reason = str(exc)
            result.steps.append(entry)
            continue
        try:
            entry.transaction_hash = rpc.send(step.sender, step.to, data, step.value)
            if rpc.receipt_status(entry.transaction_hash) == 0:
                entry.reverted = True
                entry.reason = "the transaction was mined but its status is failure"
        except Reverted as exc:
            entry.reverted = True
            entry.reason = str(exc)
        result.steps.append(entry)

    after = _snapshot(rpc, scenario)
    for key, value in after.items():
        if before.get(key) == value:
            continue
        parts = key.split(":")
        if parts[0] == "balance":
            result.changes.append(Change(kind="balance", address=parts[1], before=before.get(key, "0x0"), after=value))
        else:
            result.changes.append(Change(kind="slot", address=parts[1], slot=parts[2],
                                         before=before.get(key, "0x"), after=value))
    result.end_block = rpc.block_number()
    return result
