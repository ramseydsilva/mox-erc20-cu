"""Phase B: the seller as a real x402 resource server, driven by the real SDK
client against a FakeFacilitatorClient (offline). Exercises our actual catalog
(market insight + The Gilded Fork) — flat and dynamic USD pricing, the /services
directory feed, and fulfilment."""

import base64
import json
import socket
import threading
import time

import pytest
import requests as plain
import uvicorn
from eth_account import Account

from x402 import x402ClientSync
from x402.http.clients.requests import x402_requests
from x402.mechanisms.evm.exact.register import register_exact_evm_client
from x402.mechanisms.evm.signers import EthAccountSigner

from apps.seller.x402_app import build_x402_seller_app
from apps.testing import FakeFacilitatorClient
from market.catalog import insight_service
from market.reservations import LANDING_HTML, restaurant_service

NET = "eip155:84532"
FRIDAY = {"date": "2026-07-03", "time": "19:00", "party": "2"}  # dinner peak, weekend


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(app, port):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            return srv
        time.sleep(0.05)
    raise RuntimeError("server did not start")


@pytest.fixture
def seller():
    fac = FakeFacilitatorClient(NET)
    wallet = Account.create().address
    app = build_x402_seller_app(
        name="The Gilded Fork", wallet=wallet,
        services=[insight_service(), restaurant_service()],
        facilitator=fac, network=NET, landing_html=LANDING_HTML,
    )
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


def _quote_atomic(base, path):
    r = plain.get(base + path)
    assert r.status_code == 402
    reqs = json.loads(base64.b64decode(r.headers["payment-required"]))
    return reqs["accepts"][0]["amount"]


def _qs(params):
    return "&".join(f"{k}={v}" for k, v in params.items())


def test_services_catalog_lists_both(seller):
    cat = plain.get(seller["base"] + "/services").json()
    assert cat["seller"] == "The Gilded Fork"
    by_resource = {s["resource"]: s for s in cat["services"]}
    assert by_resource["/insight"]["kind"] == "flat"
    assert by_resource["/insight"]["price_usd"] == 10.0
    assert by_resource["/reserve"]["kind"] == "parameterized"
    assert by_resource["/reserve"]["pricing"]["currency"] == "USD"


def test_landing_page_served(seller):
    r = plain.get(seller["base"] + "/")
    assert r.status_code == 200 and "The Gilded Fork" in r.text


def test_flat_insight_pays_end_to_end(seller):
    assert _quote_atomic(seller["base"], "/insight") == "10000000"  # $10 → 10_000_000 (6dp)
    with _buyer_session() as s:
        r = s.get(seller["base"] + "/insight")
    assert r.status_code == 200
    assert "trending up" in r.json()["report"]
    assert r.headers.get("payment-response")
    assert len(seller["fac"].settled) == 1


def test_restaurant_dynamic_price_and_fulfilment(seller):
    # Friday dinner for two: round(12 x 1.6 x 1.4) + 2x2 = 31  → $31 → 31_000_000
    assert _quote_atomic(seller["base"], "/reserve?" + _qs(FRIDAY)) == "31000000"
    with _buyer_session() as s:
        r = s.get(seller["base"] + "/reserve?" + _qs(FRIDAY))
    assert r.status_code == 200
    body = r.json()
    assert body["confirmation"].startswith("R-")
    assert body["party"] == 2
    assert body["price_usd"] == 31
