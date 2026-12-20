"""The JSON-RPC calls callsim needs."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional


class RpcError(Exception):
    """The node did not answer, or answered with an error."""


class Reverted(Exception):
    """The node refused a transaction and gave a reason."""


class Rpc:
    def __init__(self, url: str, timeout: float = 30.0) -> None:
        self.url = url
        self.timeout = timeout
        self._id = 0

    def request(self, method: str, params: list) -> Any:
        self._id += 1
        payload = json.dumps({
            "jsonrpc": "2.0", "id": self._id, "method": method, "params": params,
        }).encode()
        request = urllib.request.Request(
            self.url, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.load(response)
        except (urllib.error.URLError, OSError) as exc:
            raise RpcError(f"could not reach {self.url}: {exc}") from exc
        except ValueError as exc:
            raise RpcError(f"{self.url} did not return JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise RpcError(f"{self.url} returned an unexpected body")
        if "error" in body:
            error = body["error"]
            message = error.get("message") if isinstance(error, dict) else str(error)
            data = error.get("data") if isinstance(error, dict) else None
            # A node often repeats the revert payload after a message that already says
            # what happened. Keep the message, and the data only when it adds something.
            detail = "" if (data is None or len(str(message or "")) > 20) else f" {data}"
            raise Reverted(f"{message}{detail}")
        return body.get("result")

    def call(self, to: str, data: str, sender: Optional[str] = None, value: int = 0) -> str:
        transaction = {"to": to, "data": data}
        if sender:
            transaction["from"] = sender
        if value:
            transaction["value"] = hex(value)
        result = self.request("eth_call", [transaction, "latest"])
        if not isinstance(result, str):
            raise RpcError("eth_call returned no data")
        return result

    def send(self, sender: str, to: str, data: str, value: int = 0) -> str:
        transaction = {"from": sender, "to": to, "data": data, "value": hex(value)}
        result = self.request("eth_sendTransaction", [transaction])
        if not isinstance(result, str):
            raise RpcError("eth_sendTransaction returned no transaction hash")
        return result

    def balance(self, address: str) -> int:
        result = self.request("eth_getBalance", [address, "latest"])
        if not isinstance(result, str):
            raise RpcError("eth_getBalance returned nothing")
        return int(result, 16)

    def storage(self, address: str, slot: str) -> str:
        result = self.request("eth_getStorageAt", [address, slot, "latest"])
        if not isinstance(result, str):
            raise RpcError("eth_getStorageAt returned nothing")
        return result

    def receipt_status(self, transaction_hash: str, attempts: int = 5) -> int:
        import time

        result = None
        for attempt in range(attempts):
            result = self.request("eth_getTransactionReceipt", [transaction_hash])
            if isinstance(result, dict) and result.get("status") is not None:
                return int(result["status"], 16)
            if attempt + 1 < attempts:
                time.sleep(0.3)
        raise RpcError(
            f"no receipt for {transaction_hash} after {attempts} attempts. The node accepted the "
            f"transaction and has not reported its result, so this run cannot say what it did."
        )

    def block_number(self) -> int:
        result = self.request("eth_blockNumber", [])
        if not isinstance(result, str):
            raise RpcError("eth_blockNumber returned nothing")
        return int(result, 16)
