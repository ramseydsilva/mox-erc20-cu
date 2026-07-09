"""The buyer client: discover via the facilitator directory, then pay through the
facilitator's x402 relay."""

from __future__ import annotations

from urllib.parse import urlencode

import requests

from market import BuyerAgent, PurchaseOutcome

_TIMEOUT = 20
ONE = 10**18


def _with_params(url: str, params: dict | None) -> str:
    clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    return f"{url}?{urlencode(clean)}" if clean else url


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

    def balance(self) -> dict:
        """This buyer's on-chain balance, read via the facilitator (no node needed)."""
        resp = requests.get(f"{self.facilitator_url}/balance/{self.address}",
                            timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()

    def quote(self, buy_url: str, params: dict | None = None) -> dict:
        """Price a service without paying — the first x402 leg (GET → 402)."""
        url = f"{self.facilitator_url}{_with_params(buy_url, params)}"
        resp = requests.get(url, timeout=_TIMEOUT)
        if resp.status_code == 402:
            req = resp.json()["accepts"][0]
            return {"price_snek": req["max_amount_required"] / ONE,
                    "description": req["description"]}
        raise RuntimeError(f"unexpected quote response {resp.status_code}: {resp.text[:200]}")

    def buy(self, buy_url: str, params: dict | None = None) -> PurchaseOutcome:
        """Buy a service by the ``buy_url`` from the directory (+ optional params).

        Runs the full x402 loop against the facilitator: GET → 402 quote → sign →
        retry with the signed authorization → 200 + the goods.
        """
        return self._buyer.fetch(self.facilitator_url, _with_params(buy_url, params))
