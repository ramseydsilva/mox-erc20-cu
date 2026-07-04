"""The chain layer for the x402 demo.

We hide the chain behind a small ``ChainClient`` protocol so the agents and the
facilitator depend only on the protocol, and tests can run against an in-memory
``FakeChainClient`` with no anvil node.

Settlement is via EIP-3009: the buyer signs off-chain and the *submitter* (the
seller) calls ``transferWithAuthorization`` and pays the gas.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable

from market.types import PaymentPayload

ARTIFACT_PATH = Path(__file__).resolve().parent.parent / "out" / "snek_token.json"


@dataclass(frozen=True)
class Transfer:
    """A normalized ERC-20 Transfer, however the underlying chain reports it."""

    token: str
    sender: str
    receiver: str
    value: int
    tx_hash: str


@runtime_checkable
class ChainClient(Protocol):
    """The minimal chain surface the x402 demo needs."""

    chain_id: int

    def balance_of(self, token: str, who: str) -> int: ...

    def transfer(self, token: str, sender: str, to: str, amount: int) -> str:
        """Plain transfer; used to fund accounts in the demo setup."""
        ...

    def transfer_with_authorization(
        self, token: str, submitter: str, payment: PaymentPayload
    ) -> str:
        """Submit a signed EIP-3009 authorization; ``submitter`` pays gas.

        Raises on a rejected authorization (bad signature, replay, expiry).
        """
        ...

    def get_transfer(self, tx_hash: str, token: str) -> Optional[Transfer]: ...


# ---------------------------------------------------------------------------
# Real chain: web3 against a running anvil node.
# ---------------------------------------------------------------------------
class Web3ChainClient:
    """A ``ChainClient`` backed by web3 and a local anvil node."""

    def __init__(self, rpc_url: str):
        from web3 import Web3

        self._w3 = Web3(Web3.HTTPProvider(rpc_url))
        if not self._w3.is_connected():
            raise ConnectionError(
                f"Could not connect to a chain at {rpc_url}. "
                "Is anvil running?  Start it with:  anvil"
            )
        self.chain_id = self._w3.eth.chain_id
        self._accounts: dict[str, object] = {}  # checksum address -> LocalAccount
        if not ARTIFACT_PATH.exists():
            raise FileNotFoundError(
                f"Token artifact not found at {ARTIFACT_PATH}. "
                "Compile the contract first:  uv run mox compile"
            )
        artifact = json.loads(ARTIFACT_PATH.read_text())
        self._abi = artifact["abi"]
        self._bytecode = artifact["bytecode"]

    # -- account & token setup ---------------------------------------------
    def add_account(self, private_key: str) -> str:
        from eth_account import Account

        acct = Account.from_key(private_key)
        self._accounts[acct.address] = acct
        return acct.address

    def _contract(self, token: str):
        from web3 import Web3

        return self._w3.eth.contract(
            address=Web3.to_checksum_address(token), abi=self._abi
        )

    def deploy_token(self, deployer: str, initial_supply: int) -> str:
        acct = self._account(deployer)
        factory = self._w3.eth.contract(abi=self._abi, bytecode=self._bytecode)
        tx = factory.constructor(initial_supply).build_transaction(
            {
                "from": acct.address,
                "nonce": self._w3.eth.get_transaction_count(acct.address),
                "chainId": self.chain_id,
            }
        )
        receipt = self._send(tx, acct)
        return receipt["contractAddress"]

    def eip712_domain_name(self, token: str) -> str:
        # eip712Domain() returns (fields, name, version, chainId, contract, salt, ext)
        return self._contract(token).functions.eip712Domain().call()[1]

    def native_balance(self, who: str) -> int:
        from web3 import Web3

        return self._w3.eth.get_balance(Web3.to_checksum_address(who))

    # -- ChainClient surface -----------------------------------------------
    def balance_of(self, token: str, who: str) -> int:
        from web3 import Web3

        return (
            self._contract(token)
            .functions.balanceOf(Web3.to_checksum_address(who))
            .call()
        )

    def transfer(self, token: str, sender: str, to: str, amount: int) -> str:
        from web3 import Web3

        acct = self._account(sender)
        contract = self._contract(token)
        tx = contract.functions.transfer(
            Web3.to_checksum_address(to), amount
        ).build_transaction(
            {
                "from": acct.address,
                "nonce": self._w3.eth.get_transaction_count(acct.address),
                "chainId": self.chain_id,
            }
        )
        receipt = self._send(tx, acct)
        return _normalize_hash(receipt["transactionHash"].hex())

    def transfer_with_authorization(
        self, token: str, submitter: str, payment: PaymentPayload
    ) -> str:
        from web3 import Web3

        acct = self._account(submitter)
        contract = self._contract(token)
        nonce = bytes.fromhex(payment.nonce[2:])
        sig = bytes.fromhex(payment.signature[2:])
        r, s, v = sig[0:32], sig[32:64], sig[64]
        tx = contract.functions.transferWithAuthorization(
            Web3.to_checksum_address(payment.payer),
            Web3.to_checksum_address(payment.pay_to),
            payment.amount,
            payment.valid_after,
            payment.valid_before,
            nonce,
            v,
            r,
            s,
        ).build_transaction(
            {
                "from": acct.address,
                "nonce": self._w3.eth.get_transaction_count(acct.address),
                "chainId": self.chain_id,
            }
        )
        receipt = self._send(tx, acct)
        return _normalize_hash(receipt["transactionHash"].hex())

    def get_transfer(self, tx_hash: str, token: str) -> Optional[Transfer]:
        from web3.logs import DISCARD

        if not tx_hash.startswith("0x"):
            tx_hash = "0x" + tx_hash
        try:
            receipt = self._w3.eth.get_transaction_receipt(tx_hash)
        except Exception:
            return None
        if receipt is None or receipt.get("status") != 1:
            return None
        contract = self._contract(token)
        logs = contract.events.Transfer().process_receipt(receipt, errors=DISCARD)
        for entry in logs:
            args = entry["args"]
            return Transfer(
                token=token,
                sender=args["sender"],
                receiver=args["receiver"],
                value=int(args["value"]),
                tx_hash=_normalize_hash(tx_hash),
            )
        return None

    # -- internals ----------------------------------------------------------
    def _account(self, address: str):
        from web3 import Web3

        addr = Web3.to_checksum_address(address)
        if addr not in self._accounts:
            raise KeyError(f"No signing key registered for {addr}")
        return self._accounts[addr]

    def _send(self, tx: dict, acct) -> dict:
        if "gas" not in tx:
            tx["gas"] = self._w3.eth.estimate_gas(tx)
        if "gasPrice" not in tx and "maxFeePerGas" not in tx:
            tx["gasPrice"] = self._w3.eth.gas_price
        signed = acct.sign_transaction(tx)
        tx_hash = self._w3.eth.send_raw_transaction(signed.raw_transaction)
        return self._w3.eth.wait_for_transaction_receipt(tx_hash)


def _normalize_hash(tx_hash: str) -> str:
    return tx_hash if tx_hash.startswith("0x") else "0x" + tx_hash


# ---------------------------------------------------------------------------
# Fake chain: an in-memory ledger for tests (no anvil required).
# ---------------------------------------------------------------------------
class FakeChainClient:
    """In-memory ``ChainClient`` for the agent-layer tests.

    Signature validity is the token contract's job (covered by the boa tests in
    ``test_eip3009.py``); this fake reproduces the *other* guarantees the
    facilitator relies on — replay rejection, expiry, and balance movement.
    """

    def __init__(self, chain_id: int = 31337, token: str = "0xToken"):
        self.chain_id = chain_id
        self.token = token
        self._balances: dict[str, int] = {}
        self._transfers: dict[str, Transfer] = {}
        self._used_nonces: set[tuple[str, str]] = set()
        self._counter = 0

    def credit(self, who: str, amount: int) -> None:
        self._balances[who] = self._balances.get(who, 0) + amount

    def balance_of(self, token: str, who: str) -> int:
        return self._balances.get(who, 0)

    def native_balance(self, who: str) -> int:
        # Fake agents are gasless; they never hold the native token.
        return 0

    def transfer(self, token: str, sender: str, to: str, amount: int) -> str:
        return self._move(token, sender, to, amount)

    def transfer_with_authorization(
        self, token: str, submitter: str, payment: PaymentPayload
    ) -> str:
        key = (payment.payer, payment.nonce)
        if key in self._used_nonces:
            raise ValueError("snek: authorization already used")
        if time.time() >= payment.valid_before:
            raise ValueError("snek: authorization expired")
        if time.time() < payment.valid_after:
            raise ValueError("snek: authorization not yet valid")
        self._used_nonces.add(key)
        return self._move(token, payment.payer, payment.pay_to, payment.amount)

    def get_transfer(self, tx_hash: str, token: str) -> Optional[Transfer]:
        # Mirror Web3ChainClient, which only returns a Transfer for the given
        # token contract; filter by token so the fake honors the same contract.
        transfer = self._transfers.get(tx_hash)
        if transfer is None or transfer.token.lower() != token.lower():
            return None
        return transfer

    def _move(self, token: str, sender: str, to: str, amount: int) -> str:
        if self._balances.get(sender, 0) < amount:
            raise ValueError("insufficient balance")
        self._balances[sender] -= amount
        self._balances[to] = self._balances.get(to, 0) + amount
        self._counter += 1
        tx_hash = f"0x{self._counter:064x}"
        self._transfers[tx_hash] = Transfer(
            token=token, sender=sender, receiver=to, value=amount, tx_hash=tx_hash
        )
        return tx_hash
