"""The facilitator service (FastAPI) — directory + x402 relay + settlement.

Buyer-facing (x402):
* ``GET /directory``                       -> aggregated catalog across sellers
* ``GET /buy/{seller_id}/{resource}?...``  -> x402: 402 quote, or (with an
                                              ``X-PAYMENT`` header) verify → settle
                                              → fulfil → 200 + receipt.

For each purchase the facilitator: relays the quote from the seller, has the
seller verify the signature, **submits the authorization on-chain and pays the
gas**, then relays the seller's fulfilment back to the buyer.
"""

from __future__ import annotations

import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from x402 import (
    Facilitator,
    PaymentRequirements,
    decode_payment_header,
    encode_receipt_header,
)

_TIMEOUT = 15


def build_facilitator_app(
    *, chain, facilitator_wallet: str, sellers: dict[str, str], token: str
) -> FastAPI:
    """``sellers`` maps a seller_id to that seller service's base URL. ``token``
    is the settlement token address (for the read-only balance endpoint)."""
    app = FastAPI(title="Facilitator")
    # The facilitator is the on-chain settler: it submits and pays the gas.
    settler = Facilitator(chain, submitter=facilitator_wallet)

    def _seller(seller_id: str) -> str | None:
        return sellers.get(seller_id)

    @app.get("/balance/{address}")
    def balance(address: str):
        # Read-only: the facilitator has chain access, so it can report a
        # party's balance without that party needing a node.
        return {
            "address": address,
            "snek": chain.balance_of(token, address) / 10**18,
            "eth": chain.native_balance(address),
        }

    @app.get("/directory")
    def directory():
        services = []
        for seller_id, base in sellers.items():
            try:
                cat = requests.get(f"{base}/services", timeout=_TIMEOUT).json()
            except Exception:  # noqa: BLE001 - a down seller shouldn't break discovery
                continue
            for svc in cat.get("services", []):
                services.append({
                    "seller_id": seller_id,
                    "seller_name": cat.get("seller"),
                    "seller": cat.get("wallet"),
                    "buy_url": f"/buy/{seller_id}{svc['resource']}",
                    **svc,
                })
        return {"services": services}

    @app.get("/buy/{seller_id}/{resource:path}")
    def buy(seller_id: str, resource: str, request: Request):
        base = _seller(seller_id)
        if base is None:
            return JSONResponse({"error": "no such seller"}, status_code=404)
        res = "/" + resource
        params = dict(request.query_params)

        # 1. Relay the quote from the seller.
        q = requests.post(f"{base}/quote", json={"resource": res, "params": params},
                          timeout=_TIMEOUT)
        if q.status_code != 200:
            return JSONResponse(_safe_json(q), status_code=q.status_code)
        requirements = q.json()["requirements"]

        # 2. No payment yet -> hand the buyer the 402 quote.
        header = request.headers.get("X-PAYMENT")
        if not header:
            return JSONResponse({"accepts": [requirements]}, status_code=402)

        try:
            payment = decode_payment_header(header)
        except Exception:
            return JSONResponse({"error": "malformed X-PAYMENT header"}, status_code=400)

        # 3. The seller verifies the signature (its gate).
        v = requests.post(f"{base}/verify",
                          json={"requirements": requirements, "payment": payment.to_json()},
                          timeout=_TIMEOUT).json()
        if not v.get("ok"):
            return JSONResponse({"error": f"seller rejected: {v.get('reason')}",
                                 "accepts": [requirements]}, status_code=402)

        # 4. We settle on-chain and pay the gas.
        result = settler.verify_and_settle(payment, PaymentRequirements.from_json(requirements))
        if not result.ok:
            return JSONResponse({"error": result.reason, "accepts": [requirements]},
                                status_code=402)

        # 5. The seller fulfils; relay the goods + settlement receipt to the buyer.
        goods = requests.post(f"{base}/fulfill", json={"resource": res, "params": params},
                              timeout=_TIMEOUT).json()["goods"]
        return JSONResponse(
            goods, headers={"X-PAYMENT-RESPONSE": encode_receipt_header(result.receipt)}
        )

    return app


def _safe_json(resp) -> dict:
    try:
        return resp.json()
    except ValueError:
        return {"error": (resp.text or "").strip()[:200]}
