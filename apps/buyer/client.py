"""The buyer client: discover via the facilitator directory, then pay through the
facilitator's x402 relay."""

from __future__ import annotations

from urllib.parse import urlencode

import requests

from x402 import BuyerAgent, PurchaseOutcome

_TIMEOUT = 20


class BuyerClient:
    def __init__(self, account, facilitator_url: str, log=print):
        # `account` is an eth_account LocalAccount — it holds the signing key.
        self._account = account
        self.address = account.address
        self.facilitator_url = facilitator_url.rstrip("/")
        self._log = log
        self._buyer = BuyerAgent(account, log=log)

    def discover(self) -> list[dict]:
        """The catalog of services across all sellers the facilitator knows."""
        resp = requests.get(f"{self.facilitator_url}/directory", timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json().get("services", [])

    def buy(self, buy_url: str, params: dict | None = None) -> PurchaseOutcome:
        """Buy a service by the ``buy_url`` from the directory (+ optional params).

        Runs the full x402 loop against the facilitator: GET → 402 quote → sign →
        retry with the signed authorization → 200 + the goods.
        """
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        path = f"{buy_url}?{urlencode(clean)}" if clean else buy_url
        return self._buyer.fetch(self.facilitator_url, path)
