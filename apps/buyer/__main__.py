"""Run the buyer client standalone.

    FACILITATOR_URL=http://127.0.0.1:8090 python -m apps.buyer

Modes (via env):
* ``GOAL`` set   -> autonomous mode: Claude discovers, quotes, and buys to meet
  the goal within ``BUDGET_SNEK`` (needs ANTHROPIC_API_KEY).
* ``BUY_URL`` set -> buy that one service (+ ``BUY_PARAMS`` JSON).
* neither         -> just print the directory.

Other env: BUYER_KEY (optional — a fresh wallet is generated if unset),
FACILITATOR_URL.
"""

from __future__ import annotations

import json
import os

from eth_account import Account

from apps.buyer import BuyerClient


def main():
    key = os.environ.get("BUYER_KEY")
    account = Account.from_key(key) if key else Account.create()
    client = BuyerClient(account, os.environ.get("FACILITATOR_URL", "http://127.0.0.1:8090"))
    print(f"buyer wallet: {account.address}")

    goal = os.environ.get("GOAL")
    if goal:
        from apps.buyer.autonomous import run_goal

        budget = os.environ.get("BUDGET_SNEK")

        def log(actor, text):
            print(f"[{actor}] {text}")

        result = run_goal(goal=goal, buyer=client,
                          budget_snek=float(budget) if budget else None, log=log)
        print(f"\nresult: {result['status']} — {result['summary']}")
        return

    print("discovered services:")
    for s in client.discover():
        price = s.get("price_snek", s.get("kind"))
        print(f"  {s['buy_url']:32s} {s['name']}  ({price})")

    buy_url = os.environ.get("BUY_URL")
    if buy_url:
        params = json.loads(os.environ.get("BUY_PARAMS", "{}"))
        outcome = client.buy(buy_url, params)
        print(f"\npaid {outcome.paid_amount // 10**18} SNEK · tx {outcome.tx_hash}")
        print(f"received: {outcome.resource}")


if __name__ == "__main__":
    main()
