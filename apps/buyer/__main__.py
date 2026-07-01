"""Run the buyer client standalone — discover, then buy:

    FACILITATOR_URL=http://127.0.0.1:8090 python -m apps.buyer

Config via env: BUYER_KEY (optional — a fresh wallet is generated if unset),
FACILITATOR_URL, and optionally BUY_URL (+ BUY_PARAMS as JSON) to purchase a
specific service; otherwise it just prints the directory.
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
