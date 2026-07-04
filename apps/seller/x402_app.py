"""The seller as a real x402 resource server (post-migration).

Each ``market.catalog.Service`` becomes a payment-protected route: the official
``PaymentMiddlewareASGI`` issues the 402 quote (flat or dynamically priced) and
gates the resource; on a settled payment it forwards to the handler, which
fulfils the request. The seller never verifies signatures or settles itself —
that's delegated to the facilitator client (fake offline, real in live mode).

An unpaid ``GET /services`` catalog is exposed for the directory/observer, and an
optional landing page at ``/``.
"""

from __future__ import annotations

from fastapi import FastAPI, Request

from x402 import x402ResourceServer
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.http.types import PaymentOption, RouteConfig
from x402.mechanisms.evm.exact.register import register_exact_evm_server

from apps.seller.facilitator_client import DEFAULT_NETWORK
from market.catalog import Service


def _price_for(service: Service):
    """Adapt a Service price to the SDK: a flat string passes through; a callable
    becomes a DynamicPrice that reads query params off the request context."""
    if not callable(service.price):
        return service.price

    def dynamic(ctx):
        raw = ctx.adapter.get_query_params() or {}
        params = {k: (v[0] if isinstance(v, list) else v) for k, v in raw.items()}
        return service.price(params)

    return dynamic


def _flat_price_usd(service: Service) -> float | None:
    """Numeric USD for a flat service (for the directory); None if parameterized."""
    if callable(service.price):
        return None
    return float(str(service.price).lstrip("$"))


def build_x402_seller_app(
    *, name: str, wallet: str, services: list[Service], facilitator,
    network: str = DEFAULT_NETWORK, landing_html: str | None = None,
) -> FastAPI:
    server = x402ResourceServer(facilitator)
    register_exact_evm_server(server, network)

    app = FastAPI(title=name)
    routes: dict[str, RouteConfig] = {}

    for svc in services:
        # The resource handler runs only after the middleware verifies payment.
        def handler(request: Request, _svc: Service = svc):
            params = dict(request.query_params)
            return _svc.fulfill(params)

        app.get(svc.resource)(handler)
        routes[f"GET {svc.resource}"] = RouteConfig(
            accepts=[PaymentOption(scheme="exact", pay_to=wallet,
                                   price=_price_for(svc), network=network)],
            description=svc.description or svc.name,
        )

    @app.get("/services")
    def services_catalog():
        # Unpaid catalog for the directory. Flat services expose a numeric price;
        # parameterized ones expose their pricing rules (price is per-request).
        return {
            "seller": name,
            "wallet": wallet,
            "network": network,
            "services": [
                {
                    "resource": s.resource,
                    "name": s.name,
                    "description": s.description,
                    "kind": s.kind,
                    **({"price_usd": _flat_price_usd(s)} if s.kind == "flat"
                       else {"pricing": s.pricing}),
                }
                for s in services
            ],
        }

    if landing_html is not None:
        from fastapi.responses import HTMLResponse

        @app.get("/", response_class=HTMLResponse)
        def landing():
            return landing_html

    app.add_middleware(PaymentMiddlewareASGI, routes=routes, server=server)
    return app
