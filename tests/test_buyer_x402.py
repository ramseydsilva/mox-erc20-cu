"""Phase C: the buyer on the official x402 SDK, talking directly to the Phase B
seller (the gateway arrives in Phase D). Exercises discover / quote / buy and the
USD spending mandate — all offline via FakeFacilitatorClient."""

import socket
import threading
import time

import pytest
import uvicorn
from eth_account import Account

from apps.buyer import (
    Mandate,
    PaymentDeclined,
    PurchaseOutcome,
    SpendingPolicy,
    X402BuyerClient,
)
from apps.seller.x402_app import build_x402_seller_app
from apps.testing import FakeFacilitatorClient
from market.catalog import insight_service
from market.reservations import restaurant_service

NET = "eip155:84532"
FRIDAY = {"date": "2026-07-03", "time": "19:00", "party": "2"}  # -> $31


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
        facilitator=fac, network=NET,
    )
    port = _free_port()
    srv = _serve(app, port)
    try:
        yield {"base": f"http://127.0.0.1:{port}", "fac": fac, "wallet": wallet}
    finally:
        srv.should_exit = True


def _buyer(seller, mandate=None):
    # Talk directly to the seller: its /services doubles as the directory.
    return X402BuyerClient(Account.create(), seller["base"] + "/services",
                           log=lambda *a: None, mandate=mandate, network=NET)


def test_discover_yields_absolute_buy_urls(seller):
    services = {s["resource"]: s for s in _buyer(seller).discover()}
    assert services["/insight"]["buy_url"] == seller["base"] + "/insight"
    assert services["/reserve"]["kind"] == "parameterized"


def test_quote_reads_the_402_price(seller):
    b = _buyer(seller)
    assert b.quote(seller["base"] + "/insight")["price_usd"] == 10.0
    q = b.quote(seller["base"] + "/reserve", FRIDAY)
    assert q["price_usd"] == 31.0
    assert q["pay_to"].lower() == seller["wallet"].lower()


def test_buy_flat_and_dynamic(seller):
    b = _buyer(seller)
    out = b.buy(seller["base"] + "/insight")
    assert isinstance(out, PurchaseOutcome)
    assert out.paid_usd == 10.0
    assert "trending up" in out.resource["report"]
    assert out.tx_hash and out.tx_hash.startswith("0x")

    booking = b.buy(seller["base"] + "/reserve", FRIDAY)
    assert booking.paid_usd == 31.0
    assert booking.resource["confirmation"].startswith("R-")
    assert len(seller["fac"].settled) == 2


def test_mandate_blocks_over_limit_before_signing(seller):
    mandate = Mandate(SpendingPolicy(max_per_payment_usd=20))
    b = _buyer(seller, mandate)
    b.buy(seller["base"] + "/insight")  # $10, within limit
    with pytest.raises(PaymentDeclined):
        b.buy(seller["base"] + "/reserve", FRIDAY)  # $31 > $20
    assert len(seller["fac"].settled) == 1  # the reservation never settled
    assert mandate.spent_usd == 10.0


def test_mandate_daily_cap_and_allowlist(seller):
    capped = Mandate(SpendingPolicy(daily_cap_usd=15))
    b = _buyer(seller, capped)
    b.buy(seller["base"] + "/insight")  # $10, spent 10/15
    with pytest.raises(PaymentDeclined):
        b.buy(seller["base"] + "/insight")  # would be 20 > 15

    blocked = Mandate(SpendingPolicy(allowed_sellers=["0xsomeoneelse"]))
    with pytest.raises(PaymentDeclined):
        _buyer(seller, blocked).buy(seller["base"] + "/insight")
