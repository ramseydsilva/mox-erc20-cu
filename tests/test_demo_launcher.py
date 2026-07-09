"""Phase 3: exercise the launcher's wiring (apps.demo.build_topology) against a
FakeChainClient — proving one command brings up seller + facilitator, a funded
buyer transacts through the relay, and the facilitator's event feed records each
step for the observer UI. No anvil, no API key."""

from eth_account import Account

from apps.demo import build_topology
from market import FakeChainClient, insight_service
from market.restaurant import restaurant_service

ONE = 10**18
CHAIN_ID = 31337


def _topology():
    token = Account.create().address
    buyer = Account.create()
    seller_wallet = Account.create().address
    facilitator_wallet = Account.create().address
    chain = FakeChainClient(chain_id=CHAIN_ID, token=token)
    chain.credit(buyer.address, 100 * ONE)
    topo = build_topology(
        chain=chain, token=token, seller_wallet=seller_wallet,
        facilitator_wallet=facilitator_wallet, buyer_account=buyer,
        eip712_name="snek_token",
        services=[insight_service(), restaurant_service()],
    )
    return topo, buyer.address, seller_wallet


def test_launcher_brings_up_a_working_topology():
    topo, buyer_addr, seller_wallet = _topology()
    try:
        # discovery works through the facilitator directory
        resources = {s["resource"] for s in topo.buyer.discover()}
        assert {"/insight", "/reserve"} <= resources

        # a purchase settles on-chain
        outcome = topo.buyer.buy("/buy/gilded-fork/reserve",
                                 {"date": "2026-07-03", "time": "19:00", "party": 2})
        assert outcome.paid_amount == 31 * ONE
        assert topo.chain.balance_of(topo.token, buyer_addr) == 69 * ONE
        assert topo.chain.balance_of(topo.token, seller_wallet) == 31 * ONE
    finally:
        topo.stop()


def test_facilitator_records_events_for_the_observer():
    import requests

    topo, _, _ = _topology()
    try:
        topo.buyer.buy("/buy/gilded-fork/insight")
        events = requests.get(f"{topo.facilitator_url}/events").json()["events"]
        actors = {e["actor"] for e in events}
        texts = " ".join(e["text"] for e in events)
        assert actors == {"buyer", "seller", "facilitator"}
        assert "verified the signature" in texts
        assert "settled on-chain" in texts
        assert "fulfilled" in texts

        # the observer page is served and self-contained
        page = requests.get(f"{topo.facilitator_url}/").text
        assert "Facilitator Observer" in page and "/events" in page
    finally:
        topo.stop()
