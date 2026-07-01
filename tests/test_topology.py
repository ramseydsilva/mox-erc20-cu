"""Phase 1 integration test for the three-party topology.

Spins the **seller** and **facilitator** as real HTTP servers (uvicorn on
threads) and drives a purchase with the **buyer** client — proving buyer →
facilitator → seller works end to end: the seller verifies the signature, the
facilitator settles on-chain (a FakeChainClient here) and pays gas, and the
seller fulfils. Everything talks over real HTTP; no OS subprocesses.
"""

import socket
import threading
import time

import pytest
import uvicorn
from eth_account import Account

from apps.buyer import BuyerClient
from apps.facilitator import build_facilitator_app
from apps.seller import build_seller_app
from x402 import FakeChainClient, insight_service
from x402.restaurant import restaurant_service

ONE = 10**18
CHAIN_ID = 31337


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
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("server did not start")
    return server


@pytest.fixture
def topology():
    """A running seller + facilitator, a funded buyer, and the shared fake chain."""
    token = Account.create().address
    buyer = Account.create()
    seller_wallet = Account.create().address
    facilitator_wallet = Account.create().address

    chain = FakeChainClient(chain_id=CHAIN_ID, token=token)
    chain.credit(buyer.address, 100 * ONE)  # fund the buyer with SNEK

    seller_app = build_seller_app(
        name="The Gilded Fork", wallet=seller_wallet, token=token, chain_id=CHAIN_ID,
        services=[insight_service(), restaurant_service()], eip712_name="snek_token",
    )
    seller_port = _free_port()
    seller_srv = _serve(seller_app, seller_port)

    fac_app = build_facilitator_app(
        chain=chain, facilitator_wallet=facilitator_wallet,
        sellers={"gilded-fork": f"http://127.0.0.1:{seller_port}"},
    )
    fac_port = _free_port()
    fac_srv = _serve(fac_app, fac_port)

    client = BuyerClient(buyer, f"http://127.0.0.1:{fac_port}", log=lambda *a: None)
    try:
        yield {"client": client, "chain": chain, "token": token,
               "buyer": buyer.address, "seller": seller_wallet}
    finally:
        seller_srv.should_exit = True
        fac_srv.should_exit = True


def test_directory_lists_both_services(topology):
    services = topology["client"].discover()
    by_resource = {s["resource"]: s for s in services}
    assert by_resource["/insight"]["kind"] == "flat"
    assert by_resource["/insight"]["price_snek"] == 10
    assert by_resource["/insight"]["buy_url"] == "/buy/gilded-fork/insight"
    assert by_resource["/reserve"]["kind"] == "parameterized"
    assert "pricing" in by_resource["/reserve"]


def test_buy_flat_service_end_to_end(topology):
    t = topology
    outcome = t["client"].buy("/buy/gilded-fork/insight")
    assert outcome.resource["report"]  # the goods came back
    assert outcome.paid_amount == 10 * ONE
    # settled on the (fake) chain: buyer paid the seller
    assert t["chain"].balance_of(t["token"], t["buyer"]) == 90 * ONE
    assert t["chain"].balance_of(t["token"], t["seller"]) == 10 * ONE


def test_buy_restaurant_settles_dynamic_price(topology):
    t = topology
    # 2026-07-03 is a Friday, 19:00 dinner peak → 12×1.6×1.4=27, +2×2 = 31 SNEK
    outcome = t["client"].buy("/buy/gilded-fork/reserve",
                              {"date": "2026-07-03", "time": "19:00", "party": 2})
    assert outcome.paid_amount == 31 * ONE
    assert outcome.resource["confirmation"].startswith("R-")
    assert t["chain"].balance_of(t["token"], t["buyer"]) == 69 * ONE  # 100 - 31


def test_bad_signature_is_rejected_by_seller(topology):
    """A payment signed by someone other than the payer is rejected at the seller's
    verify step — it never reaches settlement."""
    t = topology
    # Point the buyer's signing key at a different account than its address.
    client = t["client"]
    imposter = Account.create()
    client._buyer._account = imposter  # signs as imposter, but payer stays buyer addr

    from x402 import PaymentDeclined
    with pytest.raises(PaymentDeclined):
        client.buy("/buy/gilded-fork/insight")
    # nothing settled
    assert t["chain"].balance_of(t["token"], t["seller"]) == 0
