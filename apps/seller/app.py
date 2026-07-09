"""The seller service (FastAPI).

The facilitator orchestrates the seller through a small internal API:

* ``GET  /services``           — the seller's catalog + wallet, for the directory.
* ``POST /quote``   {resource, params}          -> {requirements}
* ``POST /verify``  {requirements, payment}      -> {ok, reason}   (off-chain sig check)
* ``POST /fulfill`` {resource, params}           -> {goods}        (after settlement)

The seller holds only its wallet address, the token address, and its services —
**no chain client, no gas.** It verifies signatures purely off-chain via
``x402.verify_authorization``.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from market import (
    PaymentPayload,
    PaymentRequirements,
    SellerConfig,
    Service,
    verify_authorization,
)

ONE = 10**18


class _ChainId:
    """The seller needs only the chain id to build requirements — it never
    settles, so it takes this instead of a real chain client."""

    def __init__(self, chain_id: int):
        self.chain_id = chain_id


class QuoteReq(BaseModel):
    resource: str
    params: dict = {}


class VerifyReq(BaseModel):
    requirements: dict
    payment: dict


class FulfillReq(BaseModel):
    resource: str
    params: dict = {}


def build_seller_app(
    *,
    name: str,
    wallet: str,
    token: str,
    chain_id: int,
    services: list[Service],
    eip712_name: str,
    eip712_version: str = "1",
) -> FastAPI:
    config = SellerConfig(
        _ChainId(chain_id), token, wallet, asset_symbol="SNEK",
        eip712_name=eip712_name, services=services, eip712_version=eip712_version,
    )
    app = FastAPI(title=f"Seller · {name}")

    @app.get("/services")
    def list_services():
        out = []
        for resource, svc in config.services.items():
            entry = {"resource": resource, "name": svc.name,
                     "kind": svc.kind, "pay_to": wallet}
            if svc.kind == "flat":
                amount, desc = svc.quote({})
                entry["price_snek"] = amount / ONE
                entry["description"] = desc
            else:
                entry["pricing"] = svc.pricing
            out.append(entry)
        return {"seller": name, "wallet": wallet, "services": out}

    @app.post("/quote")
    def quote(body: QuoteReq):
        if body.resource not in config.services:
            raise HTTPException(404, "no such service")
        try:
            requirements = config.requirements_for(body.resource, body.params)
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, f"invalid parameters: {exc}")
        return {"requirements": requirements.to_json()}

    @app.post("/verify")
    def verify(body: VerifyReq):
        payment = PaymentPayload.from_json(body.payment)
        requirements = PaymentRequirements.from_json(body.requirements)
        ok, reason = verify_authorization(payment, requirements)
        return {"ok": ok, "reason": reason}

    @app.post("/fulfill")
    def fulfill(body: FulfillReq):
        if body.resource not in config.services:
            raise HTTPException(404, "no such service")
        return {"goods": config.services[body.resource].fulfill(body.params)}

    return app
