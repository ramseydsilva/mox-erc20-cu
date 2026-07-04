"""Tests for the Agent Payments Console backend (on the x402 SDK).

Drives the real app through FastAPI's TestClient — its lifespan brings up a real
x402 seller + our gateway in-process (offline, fake facilitator, no network). We
cover agent registration, the USD spending mandate (approve / deny by per-payment
cap), settlement, and dynamic pricing.
"""

from fastapi.testclient import TestClient

from web.app import app

FRIDAY = {"date": "2026-07-03", "time": "19:00", "party": 2}  # -> $31


def test_console_flow_end_to_end():
    with TestClient(app) as client:
        # marketplace is discovered from the gateway
        st = client.get("/api/state").json()
        assert st["asset_symbol"] == "USDC"
        by_resource = {s["resource"]: s for s in st["services"]}
        assert by_resource["/insight"]["price_usd"] == 10.0
        assert by_resource["/reserve"]["kind"] == "parameterized"

        # register an agent + grant a $20/payment mandate
        agent = client.post("/api/agents", json={"name": "buyer-1"}).json()
        aid = agent["id"]
        agent = client.put(f"/api/agents/{aid}/policy",
                           json={"max_per_payment_usd": 20, "daily_cap_usd": 50}).json()
        assert agent["policy"]["max_per_payment_usd"] == 20

        # $10 insight settles
        r = client.post(f"/api/agents/{aid}/pay",
                        json={"resource": "/insight", "params": {}}).json()
        assert r["status"] == "settled"
        assert r["paid_usd"] == 10.0
        assert r["agent"]["spent_usd"] == 10.0

        # $31 reservation is refused by the mandate ($31 > $20), before signing
        r2 = client.post(f"/api/agents/{aid}/pay",
                         json={"resource": "/reserve", "params": FRIDAY}).json()
        assert r2["status"] == "denied"
        assert r2["agent"]["spent_usd"] == 10.0  # unchanged — nothing settled

        # quoting the reservation reflects dynamic pricing
        q = client.post("/api/quote", json={"resource": "/reserve", "params": FRIDAY}).json()
        assert q["price_usd"] == 31.0


def test_quote_bad_service_404():
    with TestClient(app) as client:
        assert client.post("/api/quote", json={"resource": "/nope"}).status_code == 404


def test_run_goal_needs_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(app) as client:
        aid = client.post("/api/agents", json={"name": "a"}).json()["id"]
        r = client.post(f"/api/agents/{aid}/run-goal", json={"goal": "buy something"})
        assert r.status_code == 503
