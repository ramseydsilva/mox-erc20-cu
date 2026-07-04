"""Tests for the Agent Payments Console backend.

These drive the FastAPI route handlers directly against an in-memory
FakeChainClient and a real (localhost) seller server — so they cover agent
registration, the spending mandate (approve / deny by per-payment cap and by
seller allowlist), settlement, and the on-chain replay rejection, all without
an anvil node.
"""

import pytest
from eth_account import Account
from fastapi import HTTPException

import web.app as wa
from web.agents import ONE, AgentRegistry
from web.app import (
    AppState,
    CreateAgent,
    Fund,
    Goal,
    Pay,
    PolicyUpdate,
    create_agent,
    fund_agent,
    get_state,
    pay,
    quote,
    replay,
    run_goal_endpoint,
    update_policy,
)
from market import restaurant
from market.chain import FakeChainClient
from market.seller_agent import SellerConfig, SellerServer, insight_service


@pytest.fixture
def app_state():
    deployer = Account.create().address
    seller = Account.create().address
    token = Account.create().address  # any valid address; fake chain keys on it
    chain = FakeChainClient(chain_id=31337, token=token)
    chain.credit(deployer, 1_000_000 * ONE)
    config = SellerConfig(chain, token, seller, asset_symbol="SNEK",
                          eip712_name="snek_token",
                          services=[insight_service(), restaurant.restaurant_service()],
                          landing_html=restaurant.LANDING_HTML)
    server = SellerServer(config, log=lambda *a: None).start()
    state = AppState(chain, token, deployer, seller, config, server,
                     AgentRegistry(), anvil=None)
    wa.state = state
    try:
        yield state
    finally:
        server.stop()
        wa.state = None


def _funded_agent(amount=100):
    agent = create_agent(CreateAgent(name="Research Bot"))
    fund_agent(agent["id"], Fund(amount=amount))
    return agent["id"]


def test_state_exposes_services_and_token(app_state):
    st = get_state()
    assert st["token"] == app_state.token
    assert st["seller"] == app_state.seller_wallet
    by_resource = {s["resource"]: s for s in st["services"]}
    assert by_resource["/insight"]["price_snek"] == 10
    assert by_resource["/reserve"]["kind"] == "restaurant"
    assert "pricing" in by_resource["/reserve"]


def test_register_and_fund(app_state):
    agent = create_agent(CreateAgent(name="Research Bot"))
    assert agent["balances"]["snek"] == 0
    assert agent["balances"]["eth"] == 0  # gasless from birth

    funded = fund_agent(agent["id"], Fund(amount=100))
    assert funded["balances"]["snek"] == 100 * ONE
    assert funded["balances"]["eth"] == 0  # still no ETH


def test_payment_within_mandate_settles(app_state):
    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(max_per_payment=25, daily_cap=50))

    res = pay(aid, Pay())

    assert res["status"] == "settled"
    assert res["paid_amount"] == 10 * ONE
    assert res["resource"]["report"]
    assert res["agent"]["balances"]["snek"] == 90 * ONE
    assert res["agent"]["balances"]["eth"] == 0  # never paid gas
    assert res["agent"]["spent"] == 10 * ONE


def test_payment_over_per_payment_cap_is_denied(app_state):
    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(max_per_payment=5, daily_cap=50))  # below price

    res = pay(aid, Pay())

    assert res["status"] == "denied"
    assert "exceeds max per payment" in res["reason"]
    # No spend, balance intact — it never signed.
    assert res["agent"]["balances"]["snek"] == 100 * ONE
    assert res["agent"]["spent"] == 0


def test_payment_off_allowlist_is_denied(app_state):
    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(
        max_per_payment=25, daily_cap=100,
        allowed_sellers=["0x000000000000000000000000000000000000dEaD"],
    ))

    res = pay(aid, Pay())

    assert res["status"] == "denied"
    assert "allowlist" in res["reason"]


def test_daily_cap_blocks_second_payment(app_state):
    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(max_per_payment=10, daily_cap=10))

    first = pay(aid, Pay())
    second = pay(aid, Pay())

    assert first["status"] == "settled"
    assert second["status"] == "denied"
    assert "daily cap" in second["reason"]


@pytest.mark.parametrize("bad", [-5, float("nan"), float("inf")])
def test_fund_rejects_invalid_amount(app_state, bad):
    aid = create_agent(CreateAgent(name="Research Bot"))["id"]
    with pytest.raises(HTTPException) as exc:
        fund_agent(aid, Fund(amount=bad))
    assert exc.value.status_code == 422


def test_run_goal_drives_a_real_purchase(app_state, monkeypatch):
    """The autonomous endpoint, with a scripted Claude client, buys through the
    real settlement path and the mandate-enforced spend is recorded."""
    import anthropic
    from types import SimpleNamespace

    def tool(name, inp, tid):
        return SimpleNamespace(type="tool_use", name=name, input=inp, id=tid)

    def resp(content):
        return SimpleNamespace(content=content, stop_reason="tool_use")

    script = [
        resp([tool("get_status", {}, "a")]),
        resp([tool("buy", {"resource": "/insight"}, "b")]),
        resp([tool("done", {"summary": "Bought the insight."}, "c")]),
    ]

    class FakeClient:
        def __init__(self, *a, **k):
            self.messages = SimpleNamespace(create=lambda **kw: script.pop(0))

    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(max_per_payment=25, daily_cap=50))

    out = run_goal_endpoint(aid, Goal(goal="Buy an insight if it's 15 SNEK or less."))

    assert out["result"]["status"] == "completed"
    assert out["agent"]["balances"]["snek"] == 90 * ONE  # really settled on-chain
    assert out["agent"]["balances"]["eth"] == 0  # still gasless
    assert out["agent"]["spent"] == 10 * ONE  # mandate spend recorded


def test_run_goal_requires_api_key(app_state, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    aid = _funded_agent()
    with pytest.raises(HTTPException) as exc:
        run_goal_endpoint(aid, Goal(goal="anything"))
    assert exc.value.status_code == 503


# 2026-07-03 is a Friday; 19:00 is dinner peak → base 12 ×1.6 ×1.4 = 27, +2×2 = 31.
FRI_DINNER = {"date": "2026-07-03", "time": "19:00", "party": 2}


def test_restaurant_quote(app_state):
    q = quote(Pay(resource="/reserve", params=FRI_DINNER))
    assert q["price_snek"] == 31
    q2 = quote(Pay(resource="/reserve", params={"date": "2026-07-07",
                                                "time": "12:30", "party": 2}))
    assert q2["price_snek"] == 17  # Tuesday lunch, cheaper


def test_restaurant_quote_rejects_bad_params(app_state):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        quote(Pay(resource="/reserve", params={"date": "nope", "time": "19:00",
                                               "party": 2}))
    assert exc.value.status_code == 422


def test_restaurant_booking_settles_dynamic_price(app_state):
    aid = _funded_agent(100)
    update_policy(aid, PolicyUpdate(max_per_payment=50, daily_cap=100))

    res = pay(aid, Pay(resource="/reserve", params=FRI_DINNER))

    assert res["status"] == "settled"
    assert res["paid_amount"] == 31 * ONE  # the dynamically quoted price
    assert res["resource"]["confirmation"].startswith("R-")
    assert res["resource"]["party"] == 2
    assert res["agent"]["balances"]["snek"] == 69 * ONE  # 100 - 31
    assert res["agent"]["spent"] == 31 * ONE


def test_restaurant_booking_over_cap_is_denied(app_state):
    aid = _funded_agent(100)
    update_policy(aid, PolicyUpdate(max_per_payment=20, daily_cap=100))  # < 31

    res = pay(aid, Pay(resource="/reserve", params=FRI_DINNER))

    assert res["status"] == "denied"
    assert "exceeds max per payment" in res["reason"]
    assert res["agent"]["spent"] == 0


def test_replay_is_rejected(app_state):
    aid = _funded_agent()
    update_policy(aid, PolicyUpdate(max_per_payment=25, daily_cap=50))
    pay(aid, Pay())

    res = replay(aid, Pay())

    assert res["status"] == "rejected"
    assert res["http_status"] == 402
    assert "already used" in res["reason"]
