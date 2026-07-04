"""The buyer agent: wants a resource, pays via a signed EIP-3009 authorization.

The canonical x402 client loop, with no human in the loop — and, crucially, the
buyer **never sends a transaction or spends gas**. It only signs:

  1. GET the resource.
  2. If it gets 402, read the ``accepts`` requirements.
  3. Sign an EIP-3009 authorization for the quoted amount (off-chain).
  4. Retry the GET with the signed authorization in ``X-PAYMENT``.
  5. Return the delivered resource (and the settlement receipt).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests

from market.eip3009 import Authorization, new_nonce, sign_authorization
from market.types import (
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
    def __init__(
        self,
        account,
        log=print,
        validity_seconds: int = 600,
        payment_guard: Optional[Callable[[PaymentRequirements], Optional[str]]] = None,
    ):
        # `account` is an eth_account LocalAccount — it holds the signing key.
        self._account = account
        self.wallet = account.address
        self._log = log
        self._validity_seconds = validity_seconds
        # Called with the quoted requirements before signing; return a reason
        # string to refuse (e.g. a spending-policy violation), or None to allow.
        self._payment_guard = payment_guard
        self.last_payment_header: str | None = None  # for the replay demo

    def fetch(self, base_url: str, path: str, max_attempts: int = 2) -> PurchaseOutcome:
        url = base_url.rstrip("/") + path
        headers: dict[str, str] = {}

        for _ in range(max_attempts):
            self._log(
                "buyer",
                f"GET {path}" + (" (with X-PAYMENT)" if "X-PAYMENT" in headers else ""),
            )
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
                self._log(
                    "buyer",
                    f"402 received — price is "
                    f"{requirements.max_amount_required // 10**18} "
                    f"{requirements.asset_symbol}",
                )
                # Enforce the operator's spending mandate before signing.
                if self._payment_guard is not None:
                    reason = self._payment_guard(requirements)
                    if reason:
                        raise PaymentDeclined(f"policy: {reason}")
                self._log("buyer", "signing authorization (no gas, no tx)")
                headers["X-PAYMENT"] = self._authorize(requirements)
                self.last_payment_header = headers["X-PAYMENT"]
                continue

            raise PaymentDeclined(f"unexpected {resp.status_code}: {resp.text[:200]}")

        raise PaymentDeclined("exhausted attempts without receiving the resource")

    def _read_requirements(self, resp: requests.Response) -> PaymentRequirements:
        accepts = resp.json()["accepts"]
        # A real agent would pick the cheapest scheme it supports; we take the first.
        return PaymentRequirements.from_json(accepts[0])

    def _authorize(self, requirements: PaymentRequirements) -> str:
        auth = Authorization(
            owner=self.wallet,
            to=requirements.pay_to,
            value=requirements.max_amount_required,
            valid_after=0,
            valid_before=int(time.time()) + self._validity_seconds,
            nonce=new_nonce(),
        )
        signed = sign_authorization(
            self._account.key,
            name=requirements.eip712_name,
            version=requirements.eip712_version,
            chain_id=requirements.chain_id,
            verifying_contract=requirements.asset,
            auth=auth,
        )
        self._log("buyer", f"signed authorization (nonce 0x{auth.nonce.hex()[:12]}…)")
        payload = PaymentPayload(
            scheme=requirements.scheme,
            chain_id=requirements.chain_id,
            asset=requirements.asset,
            payer=self.wallet,
            pay_to=requirements.pay_to,
            amount=auth.value,
            valid_after=auth.valid_after,
            valid_before=auth.valid_before,
            nonce="0x" + auth.nonce.hex(),
            signature="0x" + signed.signature.hex(),
        )
        return encode_payment_header(payload)
