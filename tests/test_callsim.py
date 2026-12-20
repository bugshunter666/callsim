"""Tests for callsim. No chain: every RPC answer is a fixture."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from callsim import cli
from callsim.abi import AbiError, encode_argument, encode_call, parse_signature, selector_of
from callsim.rpc import Reverted, Rpc, RpcError
from callsim.run import RunError, run
from callsim.scenario import ScenarioError, load

SENDER = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
VAULT = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
OTHER = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"


class AbiTests(unittest.TestCase):
    def test_selector(self):
        self.assertEqual(selector_of("transfer(address,uint256)"), "0xa9059cbb")
        self.assertEqual(selector_of("withdraw(uint256)"), "0x2e1a7d4d")

    def test_address_word(self):
        self.assertEqual(encode_argument("address", SENDER), "0" * 24 + SENDER[2:].lower())

    def test_uint_word(self):
        self.assertEqual(encode_argument("uint256", "1000000000000000000"),
                         format(10 ** 18, "064x"))

    def test_bool(self):
        self.assertEqual(encode_argument("bool", True), format(1, "064x"))
        self.assertEqual(encode_argument("bool", "false"), format(0, "064x"))

    def test_bytes32_pads(self):
        self.assertEqual(encode_argument("bytes32", "0xab"), "ab".ljust(64, "0"))

    def test_whole_call(self):
        data = encode_call("transfer(address,uint256)", [SENDER, 5])
        self.assertTrue(data.startswith("0xa9059cbb"))
        self.assertEqual(len(data), 2 + 8 + 64 * 2)

    def test_unsupported_type_names_what_it_can_do(self):
        with self.assertRaises(AbiError) as caught:
            parse_signature("deposit(uint256[],bytes)")
        self.assertIn("uint256", str(caught.exception))

    def test_wrong_argument_count(self):
        with self.assertRaises(AbiError) as caught:
            encode_call("transfer(address,uint256)", [SENDER])
        self.assertIn("takes 2 argument", str(caught.exception))

    def test_bad_address(self):
        with self.assertRaises(AbiError):
            encode_argument("address", "0x1234")

    def test_negative_uint(self):
        with self.assertRaises(AbiError):
            encode_argument("uint256", -1)

    def test_bad_signature(self):
        with self.assertRaises(AbiError):
            parse_signature("withdraw")


class ScenarioTests(unittest.TestCase):
    def write(self, payload):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write(payload if isinstance(payload, str) else json.dumps(payload))
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return Path(handle.name)

    def test_reads_steps_and_watch(self):
        path = self.write({"steps": [{"from": SENDER, "to": VAULT, "sig": "deposit()", "value": "1000"}],
                           "watch": {"balances": [VAULT], "slots": [{"address": VAULT, "slot": "0x1"}]}})
        scenario = load(path)
        self.assertEqual(scenario.steps[0].value, 1000)
        self.assertEqual(scenario.watch.balances, [VAULT])
        self.assertEqual(scenario.watch.slots[0]["slot"], "0x1")

    def test_no_steps_is_an_error_that_says_what_a_scenario_is(self):
        path = self.write({"steps": []})
        with self.assertRaises(ScenarioError) as caught:
            load(path)
        self.assertIn("steps", str(caught.exception))

    def test_step_without_call_is_an_error(self):
        path = self.write({"steps": [{"from": SENDER, "to": VAULT}]})
        with self.assertRaises(ScenarioError) as caught:
            load(path)
        self.assertIn("sig", str(caught.exception))

    def test_bad_address_names_the_step(self):
        path = self.write({"steps": [{"from": "0xzz", "to": VAULT, "sig": "deposit()"}]})
        with self.assertRaises(ScenarioError) as caught:
            load(path)
        self.assertIn("step 1", str(caught.exception))

    def test_not_json(self):
        path = self.write("nope")
        with self.assertRaises(ScenarioError):
            load(path)


class FakeRpc:
    def __init__(self, balances=None, slots=None, revert_on=None, status=1, receipt_missing=False,
                 slot_after="0x02"):
        self.balances = balances or {}
        self.slots = slots or {}
        self.slot_after = slot_after
        self.revert_on = revert_on
        self.status = status
        self.receipt_missing = receipt_missing
        self.sent = []
        self.blocks = 1

    def call(self, to, data, sender=None, value=0):
        if self.revert_on and data.startswith(self.revert_on):
            raise Reverted("execution reverted: panic: arithmetic underflow or overflow (0x11)")
        return "0x"

    def send(self, sender, to, data, value=0):
        self.sent.append((sender, to, data, value))
        self.blocks += 1
        for address in list(self.balances):
            self.balances[address] += 10
        return "0x" + "11" * 32

    def receipt_status(self, transaction_hash, attempts=5):
        if self.receipt_missing:
            raise RpcError("no receipt")
        return self.status

    def balance(self, address):
        return self.balances.get(address.lower(), 0)

    def storage(self, address, slot):
        if self.sent:
            return self.slot_after
        return self.slots.get(f"{address.lower()}:{slot}", "0x" + "00" * 32)

    def block_number(self):
        return self.blocks


class RunTests(unittest.TestCase):
    def scenario(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"steps": [{"from": SENDER, "to": VAULT, "sig": "deposit()", "value": "5"}],
                   "watch": {"balances": [SENDER], "slots": [{"address": VAULT, "slot": "0x1"}]}},
                  handle)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return load(Path(handle.name))

    def test_balance_and_slot_changes_are_reported(self):
        rpc = FakeRpc(balances={SENDER.lower(): 1000}, slots={f"{VAULT.lower()}:0x1": "0x01"})
        result = run(rpc, self.scenario())
        self.assertTrue(result.ok)
        kinds = {(change.kind, change.address) for change in result.changes}
        self.assertIn(("balance", SENDER.lower()), kinds)
        self.assertIn(("slot", VAULT.lower()), kinds)

    def test_a_revert_is_caught_before_sending(self):
        rpc = FakeRpc(revert_on="0x", )
        result = run(rpc, self.scenario())
        self.assertFalse(result.ok)
        self.assertEqual(rpc.sent, [])
        self.assertIn("panic", result.steps[0].reason)

    def test_a_mined_failure_is_a_revert(self):
        rpc = FakeRpc(status=0)
        result = run(rpc, self.scenario())
        self.assertFalse(result.ok)
        self.assertIn("status is failure", result.steps[0].reason)

    def test_a_missing_receipt_is_an_error_not_a_pass(self):
        rpc = FakeRpc(receipt_missing=True)
        with self.assertRaises(RpcError):
            run(rpc, self.scenario())

    def test_a_slot_change_is_reported_with_before_and_after(self):
        rpc = FakeRpc()
        result = run(rpc, self.scenario())
        slots = [change for change in result.changes if change.kind == "slot"]
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0].after, "0x02")

    def test_bad_argument_type_is_a_run_error(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"steps": [{"from": SENDER, "to": VAULT, "sig": "go(uint256)", "args": ["x"]}]}, handle)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        with self.assertRaises(RunError):
            run(FakeRpc(), load(Path(handle.name)))


class CliTests(unittest.TestCase):
    def scenario_file(self, payload):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(payload, handle)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def run_cli(self, argv, rpc=None):
        out = io.StringIO()
        with mock.patch.object(cli, "run", return_value=rpc) if rpc is not None else mock.patch.object(
            cli, "Rpc"
        ):
            with redirect_stdout(out):
                code = cli.main(argv)
        return code, out.getvalue()

    def test_bad_scenario_exits_two(self):
        path = self.scenario_file({"steps": []})
        code, _ = self.run_cli(["--rpc", "http://x", "--scenario", path])
        self.assertEqual(code, 2)

    def test_json_output(self):
        from callsim.run import Change, Result, StepResult
        result = Result(steps=[StepResult(1, "one", SENDER, VAULT, "deposit()")],
                        changes=[Change("balance", SENDER, before="0x64", after="0x6e")],
                        start_block=1, end_block=2)
        path = self.scenario_file({"steps": [{"from": SENDER, "to": VAULT, "sig": "deposit()"}]})
        code, out = self.run_cli(["--rpc", "http://x", "--scenario", path, "--json"], rpc=result)
        payload = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(payload["changes"][0]["address"], SENDER)
        self.assertTrue(payload["ok"])

    def test_revert_exits_one(self):
        from callsim.run import Result, StepResult
        result = Result(steps=[StepResult(1, "one", SENDER, VAULT, "deposit()", reverted=True, reason="boom")])
        path = self.scenario_file({"steps": [{"from": SENDER, "to": VAULT, "sig": "deposit()"}]})
        code, out = self.run_cli(["--rpc", "http://x", "--scenario", path], rpc=result)
        self.assertEqual(code, 1)
        self.assertIn("at least one call reverted", out)


class RpcTests(unittest.TestCase):
    def test_bad_url_raises(self):
        with self.assertRaises(RpcError):
            Rpc("http://127.0.0.1:1", timeout=1.0).block_number()


if __name__ == "__main__":
    unittest.main()
