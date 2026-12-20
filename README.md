# callsim

Run a sequence of calls against a chain and see what they did to balances and storage.

```
pipx install git+https://github.com/bugshunter666/callsim
```

A finding is not "this function looks dangerous". It is "this call took three ether out of the vault and the caller never deposited anything", and the difference between the two is a state diff. `callsim` reads a small scenario file, sends each step to a chain with unlocked accounts, and prints what changed: balances before and after, and the storage slots you asked it to watch. Reverting steps are reported with the node's reason instead of passing silently.

## Use

```sh
anvil &
callsim --rpc http://127.0.0.1:8545 --scenario scenarios/withdraw.json
callsim --rpc $RPC --scenario drain.json --json
```

Exit code `0` when every step went through, `1` when a step reverted, `2` when the scenario or the node could not be read.

## The scenario file

```json
{
  "steps": [
    {"label": "a user deposits three ether", "from": "0x7099...", "to": "0x5FbD...",
     "sig": "deposit()", "value": "3000000000000000000"},
    {"label": "the same user withdraws one ether", "from": "0x7099...", "to": "0x5FbD...",
     "sig": "withdraw(uint256)", "args": ["1000000000000000000"]}
  ],
  "watch": {
    "balances": ["0x7099...", "0x5FbD..."],
    "slots": [{"address": "0x5FbD...", "slot": "0x1"}]
  }
}
```

`sig` is written the way Solidity writes it and is encoded here. `data` is accepted instead when a call needs calldata this tool cannot build. `value` is in wei.

## A real run

A vault on anvil, one deposit and one withdraw, watching the sender, the vault and slot `0x1`:

```
$ callsim --rpc http://127.0.0.1:8545 --scenario examples/deposit-withdraw.json
blocks 1 -> 3

  1. a user deposits three ether: deposit() [ok]
  2. the same user withdraws one ether: withdraw(uint256) [ok]

what changed
  balance 0x70997970c51812dc3a010c7d01b50e0d17dc79c8  10000.000000 -> 9997.999858 ETH  (-2.000142 ETH)
  balance 0x5fbdb2315678afecb367f032d93f642f64180aa3  0.000000 -> 2.000000 ETH  (2.000000 ETH)
  slot    0x5fbdb2315678afecb367f032d93f642f64180aa3 [0x1]  0x0000000000000000000000000000000000000000000000000000000000000000 -> 0x0000000000000000000000000000000000000000000000001bc16d674ec80000

every call went through
```

The sender is down `2.000142` ether: three in, one out, and the gas. The vault holds two. Slot `0x1` is the `total` variable, and it went from zero to two ether.

The same vault, a stranger asking for more than it holds:

```
$ callsim --rpc http://127.0.0.1:8545 --scenario examples/over-withdraw.json
blocks 3 -> 3

  1. a stranger withdraws more than the vault holds: withdraw(uint256) [reverted]
     reason: execution reverted: panic: arithmetic underflow or overflow (0x11)

nothing watched changed

at least one call reverted
```

Exit code `1`, and the reason is the node's own: a checked-arithmetic underflow. The step is asked with `eth_call` before it is sent, because a node will happily mine a transaction that reverts and charge for it, and a receipt alone cannot say why.

## What it does not do

- **It does not start a chain or a fork.** It talks to an RPC you give it. Anvil with unlocked accounts is the intended use; a node that wants signed transactions is not supported, because this tool holds no keys.
- **It encodes four types.** `uint256`, `address`, `bool` and `bytes32`. Anything else has to be passed as `data`, already encoded. It is not an ABI encoder.
- **It watches the slots you name.** It does not know a contract's storage layout, so it cannot tell you which slot holds a mapping entry or a balance. Give it the slot, and it tells you what changed.
- **It does not decode events.** Logs are not read. If the thing you need is an event, read the receipt yourself.
- **It is not a test framework and not a review.** It runs one sequence once, prints what changed, and exits. There is no assertion language, no report, no severity, and no record of a review. It is a small tool for showing a state change, and the judgement about that change is yours.

## Tests

26 unit tests with no chain: the encoder and its error messages, the scenario reader and what it refuses, balance and slot changes, a revert caught before sending, a transaction mined with a failure status, and a missing receipt treated as an error rather than a pass.

CI runs those on Python 3.9, 3.10 and 3.12, and adds a job on real anvil: deploy a vault, deposit, withdraw, require the balance and slot changes to be reported, then require a reverting step to exit `1`.
