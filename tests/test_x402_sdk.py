"""Phase A spike, committed as a regression test: prove the *real* official x402
SDK works end to end offline — the real client signs, the real seller middleware
issues the 402 and gates the resource, settlement is stubbed by
``FakeFacilitatorClient`` (no chain, no network, no funded wallet).

This is the seam the whole migration rests on: flat + dynamic pricing, the
``payment-required`` 402 header, and the ``payment-response`` receipt header.
"""

import base64
import json
import socket
import threading
import time

import pytest
import requests as plain
import uvicorn
from eth_account import Account
from fastapi import FastAPI

from x402 import x402ClientSync, x402ResourceServer
from x402.http.clients.requests import x402_requests
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.http.types import PaymentOption, RouteConfig
from x402.mechanisms.evm.exact.register import (
    register_exact_evm_client,
    register_exact_evm_server,
)
from x402.mechanisms.evm.signers import EthAccountSigner

from apps.testing import FakeFacilitatorClient

NET = "eip155:84532"


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server
        time.sleep(0.05)
    raise RuntimeError("server did not start")


@pytest.fixture
def seller():
    fac = FakeFacilitatorClient(NET)
    server = x402ResourceServer(fac)
    register_exact_evm_server(server, NET)
    wallet = Account.create().address

    app = FastAPI()

    @app.get("/insight")
    def insight():
        return {"report": "alpha"}

    @app.get("/reserve")
    def reserve():
        return {"confirmation": "R-1"}

    def price_reserve(ctx):  # dynamic price: $0.10 per guest
        params = ctx.adapter.get_query_params() or {}
        return f"${0.10 * int(params.get('party', 2)):.2f}"

    routes = {
        "GET /insight": RouteConfig(
            accepts=[PaymentOption(scheme="exact", pay_to=wallet, price="$0.01", network=NET)],
            description="A market insight",
        ),
        "GET /reserve": RouteConfig(
            accepts=[PaymentOption(scheme="exact", pay_to=wallet, price=price_reserve, network=NET)],
            description="A dynamically-priced reservation",
        ),
    }
    app.add_middleware(PaymentMiddlewareASGI, routes=routes, server=server)

    port = _free_port()
    srv = _serve(app, port)
    try:
        yield {"base": f"http://127.0.0.1:{port}", "fac": fac, "wallet": wallet}
    finally:
        srv.should_exit = True


def _buyer_session():
    client = x402ClientSync()
    register_exact_evm_client(client, EthAccountSigner(Account.create()))
    return x402_requests(client)


def _quote_atomic(base, path) -> str:
    """The unpaid 402 carries requirements in the base64 `payment-required` header;
    return the quoted amount in atomic units (USDC, 6dp)."""
    r = plain.get(base + path)
    assert r.status_code == 402
    reqs = json.loads(base64.b64decode(r.headers["payment-required"]))
    return reqs["accepts"][0]["amount"]


def test_flat_service_pays_end_to_end(seller):
    assert _quote_atomic(seller["base"], "/insight") == "10000"  # $0.01 → 10000 (6dp)
    with _buyer_session() as s:
        r = s.get(seller["base"] + "/insight")
    assert r.status_code == 200
    assert r.json()["report"] == "alpha"
    assert r.headers.get("payment-response")  # settlement receipt returned
    assert len(seller["fac"].settled) == 1


def test_dynamic_price_scales_with_params(seller):
    assert _quote_atomic(seller["base"], "/reserve?party=2") == "200000"  # $0.20
    assert _quote_atomic(seller["base"], "/reserve?party=4") == "400000"  # $0.40
    with _buyer_session() as s:
        r = s.get(seller["base"] + "/reserve?party=4")
    assert r.status_code == 200
    assert r.json()["confirmation"] == "R-1"
