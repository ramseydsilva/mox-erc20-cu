"""Integration test for the migrated marketplace: a real x402 seller, our
facilitator gateway (directory + observer), and an SDK buyer that pays the seller
directly. Settlement is stubbed by FakeFacilitatorClient, so it runs offline."""

from types import SimpleNamespace

import pytest
import requests as plain
from eth_account import Account

from apps.buyer import Mandate, SpendingPolicy
from apps.buyer.autonomous import run_goal
from apps.demo import build_topology
from apps.testing import FakeFacilitatorClient
from market import PaymentDeclined
from market.catalog import insight_service
from market.reservations import restaurant_service

NET = "eip155:84532"
FRIDAY = {"date": "2026-07-03", "time": "19:00", "party": "2"}  # -> $31


@pytest.fixture
def topology():
    fac = FakeFacilitatorClient(NET)
    seller_wallet = Account.create().address
    topo = build_topology(
        seller_wallet=seller_wallet, buyer_account=Account.create(),
        services=[insight_service(), restaurant_service()],
        facilitator=fac, network=NET,
    )
    try:
        yield {"topo": topo, "fac": fac, "seller_wallet": seller_wallet}
    finally:
        topo.stop()


def _svcs(topo):
    return {s["resource"]: s for s in topo.buyer.discover()}


def test_directory_lists_both_services(topology):
    topo = topology["topo"]
    svcs = _svcs(topo)
    assert svcs["/insight"]["kind"] == "flat"
    assert svcs["/insight"]["price_usd"] == 10.0
    # buy_url points straight at the seller (canonical x402), not the gateway
    assert svcs["/insight"]["buy_url"].startswith(topo.seller_url)
    assert svcs["/reserve"]["kind"] == "parameterized"


def test_flat_purchase_settles(topology):
    topo, fac = topology["topo"], topology["fac"]
    out = topo.buyer.buy(_svcs(topo)["/insight"]["buy_url"])
    assert out.paid_usd == 10.0
    assert "trending up" in out.resource["report"]
    assert len(fac.settled) == 1


def test_restaurant_dynamic_price_settles(topology):
    topo = topology["topo"]
    out = topo.buyer.buy(_svcs(topo)["/reserve"]["buy_url"], FRIDAY)
    assert out.paid_usd == 31.0
    assert out.resource["confirmation"].startswith("R-")


def test_observer_feed_records_activity(topology):
    topo = topology["topo"]
    topo.buyer.buy(_svcs(topo)["/insight"]["buy_url"])  # buyer logs stream to the gateway
    events = plain.get(f"{topo.gateway_url}/events").json()["events"]
    assert events  # the buyer streamed activity to the observer
    page = plain.get(f"{topo.gateway_url}/").text
    assert "Facilitator Observer" in page


def test_mandate_blocks_over_budget(topology):
    fac = topology["fac"]
    topo = build_topology(
        seller_wallet=Account.create().address, buyer_account=Account.create(),
        services=[insight_service(), restaurant_service()],
        facilitator=fac, network=NET,
        mandate=Mandate(SpendingPolicy(max_per_payment_usd=20)),
    )
    try:
        svcs = _svcs(topo)
        topo.buyer.buy(svcs["/insight"]["buy_url"])  # $10 ok
        with pytest.raises(PaymentDeclined):
            topo.buyer.buy(svcs["/reserve"]["buy_url"], FRIDAY)  # $31 > $20
    finally:
        topo.stop()


def test_autonomous_buyer_books_through_the_stack(topology):
    topo, fac = topology["topo"], topology["fac"]
    reserve_url = _svcs(topo)["/reserve"]["buy_url"]

    def tool(name, inp, tid):
        return SimpleNamespace(type="tool_use", name=name, input=inp, id=tid)

    def resp(content):
        return SimpleNamespace(content=content, stop_reason="tool_use")

    script = [
        resp([SimpleNamespace(type="text", text="Booking a table."),
              tool("buy", {"buy_url": reserve_url, "params": FRIDAY}, "a")]),
        resp([tool("done", {"summary": "Booked a table for two for $31."}, "b")]),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = SimpleNamespace(create=lambda **k: script.pop(0))

    result = run_goal(goal="Book a table for two this Friday under $40.",
                      buyer=topo.buyer, budget_usd=40, llm=FakeLLM(), log=lambda *a: None)
    assert result["status"] == "completed"
    assert len(fac.settled) >= 1  # a payment settled through the seller
