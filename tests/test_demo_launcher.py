"""Exercise the launcher wiring (apps.demo.build_topology + run_demo_purchase)
against a FakeFacilitatorClient — one call brings up the seller + gateway, an SDK
buyer discovers and pays the seller directly, and the observer feed is populated.
No network, no API key."""

from eth_account import Account

from apps.demo import build_topology, run_demo_purchase
from apps.testing import FakeFacilitatorClient
from market.catalog import insight_service
from market.reservations import restaurant_service

NET = "eip155:84532"


def _topology():
    fac = FakeFacilitatorClient(NET)
    topo = build_topology(
        seller_wallet=Account.create().address, buyer_account=Account.create(),
        services=[insight_service(), restaurant_service()],
        facilitator=fac, network=NET,
    )
    return topo, fac


def test_launcher_brings_up_a_working_marketplace():
    topo, fac = _topology()
    try:
        resources = {s["resource"] for s in topo.buyer.discover()}
        assert {"/insight", "/reserve"} <= resources
        # the scripted purchase (no API key) books the restaurant for $31
        result = run_demo_purchase(topo, log=topo.log)
        assert result["status"] == "completed"
        assert len(fac.settled) == 1
    finally:
        topo.stop()


def test_observer_page_and_feed_served():
    import requests

    topo, _ = _topology()
    try:
        topo.log("agent", "hello observer")
        events = requests.get(f"{topo.gateway_url}/events").json()["events"]
        assert any(e["text"] == "hello observer" for e in events)
        page = requests.get(f"{topo.gateway_url}/").text
        assert "Facilitator Observer" in page and "/events" in page
    finally:
        topo.stop()
