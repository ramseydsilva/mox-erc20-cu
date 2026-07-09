"""End-to-end x402 demo: two agents transact via a signed EIP-3009 authorization.

Run it:

    anvil &                       # start a local chain (separate terminal is fine)
    uv run python script/run_x402_demo.py

The buyer agent is a **freshly generated wallet with zero ETH**. It pays for the
resource purely by *signing* an EIP-3009 authorization — the seller agent
submits it on-chain and pays the gas. This is the property that makes x402
practical for autonomous agents: the buyer needs no native gas token and the
whole exchange is a single request/response round-trip.

The two funded anvil dev accounts are used for the deployer and seller:
    account[0] -> deployer (mints SNEK, funds the buyer with SNEK)
    account[1] -> seller agent's wallet (receives payment, pays gas)
    buyer      -> a random key with 0 ETH, holding only SNEK

These anvil dev keys are well-known, deterministic test keys — never use them
for anything real.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow `python script/run_x402_demo.py` (not just `mox run`) to find the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
from eth_account import Account

from market.buyer_agent import BuyerAgent, PaymentDeclined
from market.chain import Web3ChainClient
from market.seller_agent import RESOURCE_PATH, SellerConfig, SellerServer

RPC_URL = "http://127.0.0.1:8545"
INITIAL_SUPPLY = 1000 * 10**18
BUYER_FUNDING = 100 * 10**18

DEPLOYER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SELLER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"

ONE = 10**18

COLORS = {"buyer": "\033[36m", "seller": "\033[33m", "sys": "\033[90m"}
RESET = "\033[0m"


def log(actor: str, message: str) -> None:
    color = COLORS.get(actor, "")
    label = {"buyer": "BUYER ", "seller": "SELLER", "sys": "  --  "}.get(actor, actor)
    print(f"{color}[{label}]{RESET} {message}")


def banner(text: str) -> None:
    print(f"\n\033[1m{text}\033[0m")


def snek(amount: int) -> str:
    return f"{amount / ONE:g} SNEK"


def eth(amount: int) -> str:
    return f"{amount / ONE:g} ETH"


def main() -> int:
    banner("x402 agent-to-agent payment demo  (EIP-3009 / SNEK on local anvil)")

    # --- connect & set up the chain --------------------------------------
    try:
        chain = Web3ChainClient(RPC_URL)
    except ConnectionError as exc:
        log("sys", str(exc))
        return 1

    deployer = chain.add_account(DEPLOYER_KEY)
    seller_wallet = chain.add_account(SELLER_KEY)

    # The buyer is a brand-new key with no ETH — it can only sign, not transact.
    buyer_account = Account.create()
    chain.add_account(buyer_account.key.hex())
    buyer_wallet = buyer_account.address

    log("sys", f"connected to chain id {chain.chain_id} at {RPC_URL}")

    token = chain.deploy_token(deployer, INITIAL_SUPPLY)
    eip712_name = chain.eip712_domain_name(token)
    log("sys", f"deployed SNEK at {token} (supply {snek(INITIAL_SUPPLY)})")

    chain.transfer(token, deployer, buyer_wallet, BUYER_FUNDING)
    log("sys", f"funded buyer agent with {snek(BUYER_FUNDING)} (and no ETH)")

    # --- start the seller agent ------------------------------------------
    config = SellerConfig(
        chain, token, seller_wallet, asset_symbol="SNEK", eip712_name=eip712_name
    )
    server = SellerServer(config, log=log).start()
    log("sys", f"seller agent listening at {server.base_url}{RESOURCE_PATH}")

    buyer = BuyerAgent(buyer_account, log=log)

    banner("Balances before")
    log("sys", f"buyer   {snek(chain.balance_of(token, buyer_wallet))}, "
        f"{eth(chain.native_balance(buyer_wallet))}  (zero gas!)")
    log("sys", f"seller  {snek(chain.balance_of(token, seller_wallet))}, "
        f"{eth(chain.native_balance(seller_wallet))}")

    # --- the transaction --------------------------------------------------
    banner("Agents transact")
    try:
        outcome = buyer.fetch(server.base_url, RESOURCE_PATH)
    except PaymentDeclined as exc:
        log("sys", f"purchase failed: {exc}")
        server.stop()
        return 1

    banner("Delivered resource")
    log("sys", str(outcome.resource))

    banner("Balances after")
    log("sys", f"buyer   {snek(chain.balance_of(token, buyer_wallet))}, "
        f"{eth(chain.native_balance(buyer_wallet))}  (still zero — never paid gas)")
    log("sys", f"seller  {snek(chain.balance_of(token, seller_wallet))}, "
        f"{eth(chain.native_balance(seller_wallet))}  (paid the gas)")
    log("sys", f"settled {snek(outcome.paid_amount)} via tx {outcome.tx_hash}")

    # --- bonus: prove the on-chain replay guard --------------------------
    banner("Replay attempt (re-sending the same signed authorization)")
    if not buyer.last_payment_header:
        log("sys", "no signed authorization captured; skipping replay demo")
    else:
        replay = requests.get(
            server.base_url + RESOURCE_PATH,
            headers={"X-PAYMENT": buyer.last_payment_header},
            timeout=10,
        )
        log("sys", f"HTTP {replay.status_code}: {replay.json().get('error')}")

    server.stop()
    banner("Demo complete.")
    return 0


def moccasin_main() -> int:
    return main()


if __name__ == "__main__":
    sys.exit(main())
