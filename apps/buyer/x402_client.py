"""The buyer party on the official x402 SDK.

Holds a wallet, discovers services from a directory (a gateway's ``/directory``
or, talking directly to a seller, its ``/services``), and pays via the SDK
client — which auto-detects the 402, signs the EIP-3009 authorization, and
retries. The buyer only ever **signs**; the facilitator settles and pays gas.

The spending **mandate** is enforced SDK-agnostically: ``buy`` quotes first (an
unpaid 402 read), checks the mandate, and only then lets the SDK pay.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests as plain

from x402 import x402ClientSync
from x402.http.clients.requests import x402_requests
from x402.mechanisms.evm.exact.register import register_exact_evm_client
from x402.mechanisms.evm.signers import EthAccountSigner

from apps.buyer.mandate import Mandate, PaymentDeclined

DEFAULT_NETWORK = "eip155:84532"
USDC_DECIMALS = 6


def _asset_decimals(network: str) -> int:
    """Decimals of the settlement asset on ``network`` (USDC's 6 on the public
    networks; whatever the registered token uses on a MODE=chain dev chain)."""
    from x402.mechanisms.evm.constants import NETWORK_CONFIGS

    config = NETWORK_CONFIGS.get(network) or {}
    return config.get("default_asset", {}).get("decimals", USDC_DECIMALS)


@dataclass
class PurchaseOutcome:
    paid_usd: float
    resource: dict
    tx_hash: str | None
    network: str | None


class X402BuyerClient:
    def __init__(self, account, directory_url: str, *, log=print,
                 mandate: Mandate | None = None, network: str = DEFAULT_NETWORK):
        self._account = account
        self._directory_url = directory_url.rstrip("/")
        self._log = log
        self._mandate = mandate
        self._network = network
        # Build the SDK client once; open a paying session per purchase.
        self._client = x402ClientSync()
        register_exact_evm_client(self._client, EthAccountSigner(account), networks=network)

    # -- discovery -----------------------------------------------------------
    def discover(self) -> list[dict]:
        cat = plain.get(self._directory_url, timeout=15).json()
        services = []
        for svc in cat.get("services", []):
            # buy_url is absolute so it works whether the directory is a seller
            # (/services -> resource) or a gateway (/directory -> buy_url).
            rel = svc.get("buy_url") or svc["resource"]
            services.append({**svc, "buy_url": urljoin(self._directory_url + "/", rel)})
        return services

    # -- pricing (unpaid 402 read) ------------------------------------------
    def quote(self, buy_url: str, params: dict | None = None) -> dict:
        r = plain.get(_with_params(buy_url, params), timeout=15)
        if r.status_code != 402:
            raise RuntimeError(f"expected 402 quote, got {r.status_code}")
        reqs = json.loads(base64.b64decode(r.headers["payment-required"]))
        accept = reqs["accepts"][0]
        atomic = int(accept["amount"])
        return {
            "price_usd": atomic / 10**_asset_decimals(self._network),
            "price_atomic": atomic,
            "pay_to": accept["payTo"],
            "asset": accept["asset"],
            "network": accept["network"],
        }

    # -- purchase ------------------------------------------------------------
    def buy(self, buy_url: str, params: dict | None = None) -> PurchaseOutcome:
        # Quote first: gives the authoritative price + recipient, and is the
        # gate for the mandate. The 402 quote and the paid re-request agree
        # because the seller prices deterministically from the same params.
        q = self.quote(buy_url, params)

        if self._mandate is not None:
            reason = self._mandate.check(price_usd=q["price_usd"], pay_to=q["pay_to"])
            if reason:
                self._log("policy", f"DENIED by mandate: {reason}")
                raise PaymentDeclined(f"policy: {reason}")
            self._log("policy", "approved by mandate")

        path = _path(buy_url)
        self._log("buyer", f"signs an authorization for {path} (${q['price_usd']:g})")
        with x402_requests(self._client) as session:
            r = session.get(_with_params(buy_url, params))
        r.raise_for_status()

        receipt = _decode_receipt(r.headers.get("payment-response")) or {}
        tx = receipt.get("transaction", "")
        if tx and not tx.startswith("0x"):
            tx = "0x" + tx
        # Log the full hash — the UIs shorten it for display and link it to
        # the block explorer.
        self._log("facilitator", f"settled via the facilitator{f' · tx {tx}' if tx else ''}")
        self._log("seller", f"delivered {path}")
        if self._mandate is not None:
            self._mandate.record(q["price_usd"])
        return PurchaseOutcome(
            paid_usd=q["price_usd"],
            resource=r.json(),
            tx_hash=tx or None,
            network=receipt.get("network"),
        )

    def balance(self) -> dict:
        # The buyer has no chain client; balance is surfaced by the gateway
        # (Phase D wires GET /balance). Kept for interface compatibility.
        return {}


def _path(url: str) -> str:
    return urlparse(url).path or url


def _with_params(url: str, params: dict | None) -> str:
    if not params:
        return url
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{url}{'&' if '?' in url else '?'}{qs}"


def _decode_receipt(header: str | None) -> dict | None:
    if not header:
        return None
    return json.loads(base64.b64decode(header))
