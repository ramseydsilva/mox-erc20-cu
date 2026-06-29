"""End-to-end x402 demo: two agents transact, settling in SNEK on anvil.

Run it:

    anvil &                       # start a local chain (separate terminal is fine)
    uv run python script/run_x402_demo.py

What you'll see is the full x402 handshake between a buyer agent and a seller
agent over real HTTP, with a real on-chain SNEK transfer doing the settlement.

The three default anvil dev accounts are used as wallets:
    account[0] -> deployer (mints the SNEK supply)
    account[1] -> seller agent's wallet (receives payment)
    account[2] -> buyer agent's wallet (spends SNEK)

These private keys are anvil's well-known, deterministic test keys — safe to
hard-code in a demo, never use them for anything real.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow `python script/run_x402_demo.py` (not just `mox run`) to find the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from x402.buyer_agent import BuyerAgent, PaymentDeclined
from x402.chain import Web3ChainClient
from x402.seller_agent import RESOURCE_PATH, SellerConfig, SellerServer

RPC_URL = "http://127.0.0.1:8545"
INITIAL_SUPPLY = 1000 * 10**18
BUYER_FUNDING = 100 * 10**18

# anvil's deterministic dev keys (accounts 0, 1, 2).
DEPLOYER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SELLER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
BUYER_KEY = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"

ONE = 10**18

# ANSI colors keep the two agents' lines easy to tell apart.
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


def main() -> int:
    banner("x402 agent-to-agent payment demo  (SNEK on local anvil)")

    # --- connect & set up the chain --------------------------------------
    try:
        chain = Web3ChainClient(RPC_URL)
    except ConnectionError as exc:
        log("sys", str(exc))
        return 1

    deployer = chain.add_account(DEPLOYER_KEY)
    seller_wallet = chain.add_account(SELLER_KEY)
    buyer_wallet = chain.add_account(BUYER_KEY)
    log("sys", f"connected to chain id {chain.chain_id} at {RPC_URL}")

    token = chain.deploy_token(deployer, INITIAL_SUPPLY)
    log("sys", f"deployed SNEK at {token} (supply {snek(INITIAL_SUPPLY)})")

    chain.transfer(token, deployer, buyer_wallet, BUYER_FUNDING)
    log("sys", f"funded buyer agent with {snek(BUYER_FUNDING)}")

    # --- start the seller agent ------------------------------------------
    config = SellerConfig(chain, token, seller_wallet, asset_symbol="SNEK")
    server = SellerServer(config, log=log).start()
    log("sys", f"seller agent listening at {server.base_url}{RESOURCE_PATH}")

    buyer = BuyerAgent(chain, buyer_wallet, log=log)

    banner("Balances before")
    log("sys", f"buyer  {snek(chain.balance_of(token, buyer_wallet))}"
        f"   seller {snek(chain.balance_of(token, seller_wallet))}")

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
    log("sys", f"buyer  {snek(chain.balance_of(token, buyer_wallet))}"
        f"   seller {snek(chain.balance_of(token, seller_wallet))}")
    log("sys", f"settled {snek(outcome.paid_amount)} via tx {outcome.tx_hash}")

    # --- bonus: prove the replay guard works -----------------------------
    banner("Replay attempt (reusing the same paid tx)")
    _demo_replay_guard(config, buyer_wallet, outcome.tx_hash, token)

    server.stop()
    banner("Demo complete.")
    return 0


def _demo_replay_guard(config, buyer_wallet, tx_hash, token):
    """Show that re-presenting an already-redeemed payment is rejected."""
    from x402.types import PaymentPayload

    requirements = config.requirements()
    replay = PaymentPayload(
        scheme=requirements.scheme,
        chain_id=requirements.chain_id,
        asset=token,
        payer=buyer_wallet,
        pay_to=requirements.pay_to,
        amount=requirements.max_amount_required,
        tx_hash=tx_hash,
    )
    result = config.facilitator.verify_and_settle(replay, requirements)
    verdict = "REJECTED" if not result.ok else "ACCEPTED (!)"
    log("seller", f"{verdict}: {result.reason}")


def moccasin_main() -> int:
    return main()


if __name__ == "__main__":
    sys.exit(main())
