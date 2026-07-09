"""The seller agent: an HTTP service that sells resources behind an x402 paywall.

A seller hosts one or more **services**, each at its own resource path. A first
request (no payment) gets a real ``402 Payment Required`` with the x402
``accepts`` requirements (the price may be computed dynamically from the request,
e.g. a restaurant quote that varies by date/time). A repeat request carrying a
valid ``X-PAYMENT`` header gets ``200`` and the goods, plus an
``X-PAYMENT-RESPONSE`` settlement receipt. An optional landing page is served at
``/`` so the seller reads like a real website.

This is a plain ``http.server`` so the demo has no web-framework dependency and
the bytes on the wire are exactly the bytes x402 describes.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlparse

from market.facilitator import Facilitator
from market.types import (
    SCHEME,
    PaymentRequirements,
    decode_payment_header,
    encode_receipt_header,
)

# The original flat-price demo service.
RESOURCE_PATH = "/insight"
PRICE_WEI = 10 * 10**18  # 10 SNEK


@dataclass
class Service:
    """One thing a seller sells at ``resource``.

    ``quote(query) -> (amount_wei, description)`` prices the request (the query
    is the parsed URL query string, so price can vary by date/time/etc.).
    ``fulfill(query) -> dict`` produces the delivered payload after settlement.
    """

    resource: str
    name: str
    quote: Callable[[dict], tuple[int, str]]
    fulfill: Callable[[dict], dict]
    # Directory metadata: "flat" (price known with no params) or "parameterized"
    # (e.g. the restaurant — price depends on the request). ``pricing`` carries
    # human/agent-readable rules for parameterized services.
    kind: str = "flat"
    pricing: dict | None = None


def insight_service() -> Service:
    """The original flat-price 'market insight' service."""

    def quote(_query: dict) -> tuple[int, str]:
        return PRICE_WEI, "One premium market-insight report, machine-readable."

    def fulfill(_query: dict) -> dict:
        return {
            "report": "Agentic-commerce flows on SNEK rails are trending up.",
            "confidence": 0.87,
            "as_of": "2026-06-26",
        }

    return Service(resource=RESOURCE_PATH, name="Market insight",
                   quote=quote, fulfill=fulfill, kind="flat")


class SellerConfig:
    def __init__(
        self,
        chain,
        token_address: str,
        wallet: str,
        asset_symbol: str,
        eip712_name: str,
        services: list[Service] | None = None,
        eip712_version: str = "1",
        landing_html: str | None = None,
    ):
        # The seller submits the buyer's signed authorization and pays the gas.
        self.facilitator = Facilitator(chain, submitter=wallet)
        self.token_address = token_address
        self.wallet = wallet
        self.asset_symbol = asset_symbol
        self.chain_id = chain.chain_id
        self.eip712_name = eip712_name
        self.eip712_version = eip712_version
        self.services = {s.resource: s for s in (services or [insight_service()])}
        self.landing_html = landing_html

    def requirements_for(self, resource: str, query: dict) -> PaymentRequirements:
        """Price ``resource`` for this ``query`` (raises ValueError on bad input)."""
        service = self.services[resource]
        amount, description = service.quote(query)
        return PaymentRequirements(
            scheme=SCHEME,
            network="anvil-local",
            chain_id=self.chain_id,
            asset=self.token_address,
            asset_symbol=self.asset_symbol,
            pay_to=self.wallet,
            max_amount_required=amount,
            resource=resource,
            description=description,
            eip712_name=self.eip712_name,
            eip712_version=self.eip712_version,
        )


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

        def _html(self, body: str):
            payload = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}

            if path == "/" and config.landing_html is not None:
                self._html(config.landing_html)
                return
            if path not in config.services:
                self._json(404, {"error": "not found"})
                return

            # Price the request. Bad parameters (e.g. invalid date) -> 400.
            try:
                requirements = config.requirements_for(path, query)
            except (ValueError, KeyError) as exc:
                self._json(400, {"error": f"invalid request: {exc}"})
                return

            payment_header = self.headers.get("X-PAYMENT")

            # No payment yet -> quote the price with a real 402.
            if not payment_header:
                log("seller", f"402 Payment Required for {path} "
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
                config.services[path].fulfill(query),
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
