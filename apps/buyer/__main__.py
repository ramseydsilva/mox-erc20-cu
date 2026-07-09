"""Run the buyer party standalone against a gateway directory.

    FACILITATOR_URL=http://127.0.0.1:8090 BUYER_KEY=0x... python -m apps.buyer

Modes (via env):
* ``GOAL`` set    -> autonomous mode: Claude discovers, prices, and buys to meet
  the goal within ``BUDGET_USD`` (needs ANTHROPIC_API_KEY).
* ``BUY_URL`` set -> buy that one service (absolute seller URL; + ``BUY_PARAMS`` JSON).
* neither         -> just print the directory.

Other env: BUYER_KEY (a fresh wallet is generated if unset — it must hold testnet
USDC to actually pay), FACILITATOR_URL (the gateway), NETWORK (default eip155:84532),
MAX_PER_PAYMENT_USD / DAILY_CAP_USD (optional mandate limits).
"""

from __future__ import annotations

import json
import os

from eth_account import Account

from apps.buyer import Mandate, SpendingPolicy, X402BuyerClient
from apps.seller.facilitator_client import DEFAULT_NETWORK


def _mandate() -> Mandate | None:
    mpp = os.environ.get("MAX_PER_PAYMENT_USD")
    cap = os.environ.get("DAILY_CAP_USD")
    if not (mpp or cap):
        return None
    return Mandate(SpendingPolicy(
        max_per_payment_usd=float(mpp) if mpp else None,
        daily_cap_usd=float(cap) if cap else None,
    ))


def main():
    key = os.environ.get("BUYER_KEY")
    account = Account.from_key(key) if key else Account.create()
    gateway = os.environ.get("FACILITATOR_URL", "http://127.0.0.1:8090")
    network = os.environ.get("NETWORK", DEFAULT_NETWORK)

    def log(actor, text):
        print(f"[{actor}] {text}")

    buyer = X402BuyerClient(account, f"{gateway}/directory", log=log,
                            mandate=_mandate(), network=network)
    print(f"buyer wallet: {account.address}")

    goal = os.environ.get("GOAL")
    if goal:
        from apps.buyer.autonomous import run_goal

        budget = os.environ.get("BUDGET_USD")
        result = run_goal(goal=goal, buyer=buyer,
                          budget_usd=float(budget) if budget else None, log=log)
        print(f"\nresult: {result['status']} — {result['summary']}")
        return

    print("discovered services:")
    for s in buyer.discover():
        price = s.get("price_usd", s.get("kind"))
        print(f"  {s['buy_url']:48s} {s['name']}  ({price})")

    buy_url = os.environ.get("BUY_URL")
    if buy_url:
        params = json.loads(os.environ.get("BUY_PARAMS", "{}"))
        outcome = buyer.buy(buy_url, params)
        print(f"\npaid ${outcome.paid_usd:g} · tx {outcome.tx_hash}")
        print(f"received: {outcome.resource}")


if __name__ == "__main__":
    main()
