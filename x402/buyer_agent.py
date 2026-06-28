"""The buyer agent: wants a resource, handles the x402 flow autonomously.

It performs the canonical x402 client loop with no human in the loop:

  1. GET the resource.
  2. If it gets 402, read the ``accepts`` requirements.
  3. Pay on-chain (a real SNEK transfer to the seller).
  4. Retry the GET with an ``X-PAYMENT`` header proving the payment.
  5. Return the delivered resource (and the settlement receipt).
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

from x402.chain import ChainClient
from x402.types import (
    PaymentPayload,
    PaymentRequirements,
    decode_receipt_header,
    encode_payment_header,
)


@dataclass
class PurchaseOutcome:
    resource: dict
    paid_amount: int
    tx_hash: str
    asset_symbol: str


class PaymentDeclined(RuntimeError):
    pass


class BuyerAgent:
    def __init__(self, chain: ChainClient, wallet: str, log=print):
        self._chain = chain
        self.wallet = wallet
        self._log = log

    def fetch(self, base_url: str, path: str, max_attempts: int = 2) -> PurchaseOutcome:
        url = base_url.rstrip("/") + path
        headers: dict[str, str] = {}

        for _ in range(max_attempts):
            self._log("buyer", f"GET {path}"
                      + (" (with X-PAYMENT)" if "X-PAYMENT" in headers else ""))
            resp = requests.get(url, headers=headers, timeout=10)

            if resp.status_code == 200:
                receipt_header = resp.headers.get("X-PAYMENT-RESPONSE")
                receipt = (
                    decode_receipt_header(receipt_header) if receipt_header else None
                )
                self._log("buyer", "200 OK — resource received")
                return PurchaseOutcome(
                    resource=resp.json(),
                    paid_amount=receipt.amount if receipt else 0,
                    tx_hash=receipt.tx_hash if receipt else "",
                    asset_symbol=receipt.asset_symbol if receipt else "",
                )

            if resp.status_code == 402:
                requirements = self._read_requirements(resp)
                self._log("buyer", f"402 received — price is "
                          f"{requirements.max_amount_required // 10**18} "
                          f"{requirements.asset_symbol}; paying on-chain")
                headers["X-PAYMENT"] = self._pay(requirements)
                continue

            raise PaymentDeclined(
                f"unexpected {resp.status_code}: {resp.text[:200]}"
            )

        raise PaymentDeclined("exhausted attempts without receiving the resource")

    def _read_requirements(self, resp: requests.Response) -> PaymentRequirements:
        accepts = resp.json()["accepts"]
        # A real agent would pick the cheapest scheme it supports; we take the first.
        return PaymentRequirements.from_json(accepts[0])

    def _pay(self, requirements: PaymentRequirements) -> str:
        tx_hash = self._chain.transfer(
            token=requirements.asset,
            sender=self.wallet,
            to=requirements.pay_to,
            amount=requirements.max_amount_required,
        )
        self._log("buyer", f"settled on-chain: tx {tx_hash[:14]}…")
        payload = PaymentPayload(
            scheme=requirements.scheme,
            chain_id=requirements.chain_id,
            asset=requirements.asset,
            payer=self.wallet,
            pay_to=requirements.pay_to,
            amount=requirements.max_amount_required,
            tx_hash=tx_hash,
        )
        return encode_payment_header(payload)
