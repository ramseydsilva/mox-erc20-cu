"""The seller agent: an HTTP service that sells a resource behind an x402 paywall.

It exposes one paid endpoint, ``GET /insight``. The first request (no payment)
gets a real ``402 Payment Required`` with the x402 ``accepts`` requirements in
the body. A repeat request carrying a valid ``X-PAYMENT`` header gets ``200`` and
the goods, plus an ``X-PAYMENT-RESPONSE`` settlement receipt.

This is a plain ``http.server`` so the demo has no web-framework dependency and
the bytes on the wire are exactly the bytes x402 describes.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from x402.facilitator import Facilitator
from x402.types import (
    SCHEME,
    PaymentRequirements,
    decode_payment_header,
    encode_receipt_header,
)

# The resource this agent sells, and its price.
RESOURCE_PATH = "/insight"
PRICE_WEI = 10 * 10**18  # 10 SNEK


class SellerConfig:
    def __init__(
        self,
        chain,
        token_address: str,
        wallet: str,
        asset_symbol: str,
        eip712_name: str,
        eip712_version: str = "1",
    ):
        # The seller submits the buyer's signed authorization and pays the gas.
        self.facilitator = Facilitator(chain, submitter=wallet)
        self.token_address = token_address
        self.wallet = wallet
        self.asset_symbol = asset_symbol
        self.chain_id = chain.chain_id
        self.eip712_name = eip712_name
        self.eip712_version = eip712_version

    def requirements(self) -> PaymentRequirements:
        return PaymentRequirements(
            scheme=SCHEME,
            network="anvil-local",
            chain_id=self.chain_id,
            asset=self.token_address,
            asset_symbol=self.asset_symbol,
            pay_to=self.wallet,
            max_amount_required=PRICE_WEI,
            resource=RESOURCE_PATH,
            description="One premium market-insight report, machine-readable.",
            eip712_name=self.eip712_name,
            eip712_version=self.eip712_version,
        )

    def deliver(self) -> dict:
        """The actual paid-for goods."""
        return {
            "report": "Agentic-commerce flows on SNEK rails are trending up.",
            "confidence": 0.87,
            "as_of": "2026-06-26",
        }


def _make_handler(config: SellerConfig, log):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silence default stderr logging
            pass

        def _json(self, status: int, body: dict, extra_headers: dict | None = None):
            payload = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path != RESOURCE_PATH:
                self._json(404, {"error": "not found"})
                return

            requirements = config.requirements()
            payment_header = self.headers.get("X-PAYMENT")

            # No payment yet -> quote the price with a real 402.
            if not payment_header:
                log("seller", f"402 Payment Required for {RESOURCE_PATH} "
                    f"({requirements.max_amount_required // 10**18} "
                    f"{requirements.asset_symbol})")
                self._json(402, {"accepts": [requirements.to_json()]})
                return

            # Payment presented -> submit the signed authorization and settle.
            try:
                payment = decode_payment_header(payment_header)
            except Exception:
                self._json(400, {"error": "malformed X-PAYMENT header"})
                return

            log("seller", "submitting buyer's signed authorization on-chain "
                "(seller pays gas)")
            result = config.facilitator.verify_and_settle(payment, requirements)
            if not result.ok:
                log("seller", f"payment rejected: {result.reason}")
                self._json(402, {"error": result.reason,
                                 "accepts": [requirements.to_json()]})
                return

            log("seller", f"settled on-chain (tx {result.receipt.tx_hash[:14]}…); "
                "delivering resource")
            self._json(
                200,
                config.deliver(),
                {"X-PAYMENT-RESPONSE": encode_receipt_header(result.receipt)},
            )

    return Handler


class SellerServer:
    """Runs the seller agent's HTTP service on a background thread."""

    def __init__(self, config: SellerConfig, host="127.0.0.1", port=0, log=print):
        self._httpd = ThreadingHTTPServer((host, port), _make_handler(config, log))
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address
        return f"http://{host}:{port}"

    def start(self) -> "SellerServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
