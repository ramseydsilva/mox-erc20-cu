"""Bootstrap a chain for ``MODE=chain``: deploy the SNEK token (our EIP-3009
settlement asset) and optionally fund a buyer wallet.

    anvil                                        # in another terminal
    uv run python -m script.setup_chain          # deploy + print env exports
    BUYER_ADDRESS=0x... uv run python -m script.setup_chain   # ...and fund it

Uses the precompiled artifact in ``out/snek_token.json`` (regenerate with
``mox compile``), deploying from ``FACILITATOR_KEY`` (default: anvil's
prefunded account #0, which then also holds the entire token supply and pays
settlement gas). Works against any EVM RPC — set ``RPC_URL`` for non-anvil
chains. On a Tenderly Base-mainnet fork you don't need this at all: use the
real USDC contract plus Tenderly's ``tenderly_setErc20Balance`` cheatcode.
"""

from __future__ import annotations

import json
import os
import pathlib
import time

from eth_account import Account
from web3 import Web3

from apps.chain import ANVIL_KEY_0, DEFAULT_RPC_URL, fund_wallet

ARTIFACT = pathlib.Path(__file__).parent.parent / "out" / "snek_token.json"
INITIAL_SUPPLY_TOKENS = 1_000_000  # "$1M" of 18-decimals SNEK-as-test-USD
DEFAULT_BUYER_FUND_USD = 100.0


def _connect(rpc_url: str, timeout_s: float = 60.0) -> Web3:
    """Wait for the RPC to come up (the anvil sidecar may start after us)."""
    w3 = Web3(Web3.HTTPProvider(rpc_url))
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if w3.is_connected():
                return w3
        except Exception:  # noqa: BLE001 - connection refused while booting
            pass
        time.sleep(1)
    raise SystemExit(f"no RPC at {rpc_url} — start `anvil` first (or set RPC_URL)")


def deploy_token(rpc_url: str, deployer_key: str) -> str:
    artifact = json.loads(ARTIFACT.read_text())
    w3 = _connect(rpc_url)
    deployer = Account.from_key(deployer_key)
    contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    tx = contract.constructor(INITIAL_SUPPLY_TOKENS * 10**18).build_transaction({
        "from": deployer.address,
        "nonce": w3.eth.get_transaction_count(deployer.address),
    })
    signed = w3.eth.account.sign_transaction(tx, deployer.key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    return receipt["contractAddress"]


def main() -> None:
    rpc_url = os.environ.get("RPC_URL", DEFAULT_RPC_URL)
    key = os.environ.get("FACILITATOR_KEY", ANVIL_KEY_0)

    # Idempotent boot: when TOKEN_ADDRESS is pinned (the pod hardcodes the
    # deterministic nonce-0 address) and code is already there, don't redeploy
    # — a container restart against a still-running chain reuses the token.
    pinned = os.environ.get("TOKEN_ADDRESS")
    if pinned:
        w3 = _connect(rpc_url)
        if w3.eth.get_code(Web3.to_checksum_address(pinned)):
            print(f"SNEK already deployed at {pinned} — reusing")
            return

    token = deploy_token(rpc_url, key)
    print(f"SNEK (EIP-3009 test-USD) deployed at {token}")

    buyer = os.environ.get("BUYER_ADDRESS")
    if buyer:
        from apps.chain import ChainSettings

        settings = ChainSettings(network="", rpc_url=rpc_url, token_address=token,
                                 token_name="snek_token", token_version="1",
                                 token_decimals=18, facilitator_key=key)
        amount = float(os.environ.get("BUYER_FUND_USD", DEFAULT_BUYER_FUND_USD))
        fund_wallet(settings, key, buyer, amount)
        print(f"funded {buyer} with ${amount:g}")

    print("\nRun the demo (or console) against this chain with:\n")
    print(f"  export MODE=chain TOKEN_ADDRESS={token}")
    if rpc_url != DEFAULT_RPC_URL:
        print(f"  export RPC_URL={rpc_url}")
    print("  uv run python -m apps.demo        # or: uv run python -m web.app")


if __name__ == "__main__":
    main()
