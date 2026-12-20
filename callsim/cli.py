"""Command line entry point for callsim."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .rpc import Rpc, RpcError
from .run import Result, RunError, run
from .scenario import ScenarioError, load

EXIT_OK = 0
EXIT_REVERTED = 1
EXIT_USAGE = 2


def _eth(value: int) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{abs(value) / 10 ** 18:.6f}"


def _delta(value: int) -> str:
    """Small changes are wei, and printing them as 0.000000 ETH hides them."""
    if abs(value) < 10 ** 12:
        return f"{value} wei"
    return f"{_eth(value)} ETH"


def render(result: Result) -> str:
    lines = [f"blocks {result.start_block} -> {result.end_block}", ""]
    for step in result.steps:
        status = "reverted" if step.reverted else "ok"
        line = f"  {step.index}. {step.label}: {step.description} [{status}]"
        lines.append(line)
        if step.reverted and step.reason:
            lines.append(f"     reason: {step.reason}")
    lines.append("")
    if not result.changes:
        lines.append("nothing watched changed")
    else:
        lines.append("what changed")
        for change in result.changes:
            if change.kind == "balance":
                delta = change.delta()
                lines.append(
                    f"  balance {change.address}  {_eth(int(change.before, 16))} -> "
                    f"{_eth(int(change.after, 16))} ETH  ({_delta(delta or 0)})"
                )
            else:
                lines.append(f"  slot    {change.address} [{change.slot}]  {change.before} -> {change.after}")
    lines.append("")
    lines.append("every call went through" if result.ok else "at least one call reverted")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="callsim",
        description="Run a sequence of calls against a chain and show the balance and storage changes they caused.",
        epilog="Examples:\n"
               "  callsim --rpc http://127.0.0.1:8545 --scenario scenarios/withdraw.json\n"
               "  callsim --rpc $RPC --scenario drain.json --json\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--rpc", required=True, help="JSON-RPC endpoint with unlocked accounts, such as anvil")
    p.add_argument("--scenario", required=True, help="the JSON file with the steps and what to watch")
    p.add_argument("--timeout", type=float, default=30.0, help="RPC timeout in seconds")
    p.add_argument("--json", action="store_true", help="machine readable output")
    p.add_argument("--version", action="version", version=f"callsim {__version__}")
    args = p.parse_args(argv)

    try:
        scenario = load(Path(args.scenario))
    except ScenarioError as exc:
        print(f"callsim: {exc}", file=sys.stderr)
        return EXIT_USAGE

    rpc = Rpc(args.rpc, args.timeout)
    try:
        result = run(rpc, scenario)
    except RunError as exc:
        print(f"callsim: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except RpcError as exc:
        print(f"callsim: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
    else:
        print(render(result))
    return EXIT_OK if result.ok else EXIT_REVERTED
