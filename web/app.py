"""FastAPI backend for the Agent Payments Console (on the official x402 rails).

One-command bring-up: starting this app runs a real x402 **seller** and our
**facilitator gateway** in-process (offline by default, settling through a fake
facilitator — no chain, no network). The operator registers agents, grants each a
USD spending **mandate**, and watches them buy — every payment gated by the
mandate before the agent signs.

    uv run python -m web.app          # then open http://127.0.0.1:8000

Set ``MODE=live`` to settle real USDC on Base Sepolia via x402.org (each agent
wallet must then hold a little testnet USDC).
"""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from eth_account import Account
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from apps.buyer import PaymentDeclined, SpendingPolicy, X402BuyerClient
from apps.demo import _free_port, _poster, _serve
from apps.facilitator.app import build_gateway_app
from apps.seller.facilitator_client import DEFAULT_NETWORK, make_facilitator_client
from apps.seller.x402_app import build_x402_seller_app
from market.catalog import insight_service
from market.reservations import LANDING_HTML, restaurant_service
from web.agents import AgentRegistry

STATIC_DIR = Path(__file__).resolve().parent / "static"
SELLER_ID = "gilded-fork"


@dataclass
class AppState:
    seller_wallet: str
    seller_url: str
    gateway_url: str
    network: str
    mode: str
    registry: AgentRegistry
    market: X402BuyerClient  # shared, no-mandate client for discovery + quotes
    servers: list
    chain: object | None = None  # ChainSettings when MODE=chain, else None


state: AppState | None = None


def _bring_up() -> AppState:
    mode = os.environ.get("MODE", "offline")
    chain = None
    if mode == "chain":
        from apps.chain import chain_settings_from_env, make_chain_facilitator

        chain = chain_settings_from_env()
        network = chain.network
        facilitator = make_chain_facilitator(chain)
    else:
        network = os.environ.get("NETWORK", DEFAULT_NETWORK)
        facilitator = make_facilitator_client(mode, network=network,
                                              url=os.environ.get("FACILITATOR_URL"))
    seller_wallet = os.environ.get("SELLER_WALLET") or Account.create().address

    seller_app = build_x402_seller_app(
        name="The Gilded Fork", wallet=seller_wallet,
        services=[insight_service(), restaurant_service()],
        facilitator=facilitator, network=network, landing_html=LANDING_HTML,
    )
    # Bind host/port are overridable so a deployment can expose the seller and
    # gateway behind their own ingress hosts; defaults stay loopback + free
    # port. Internal URLs always use loopback regardless of the bind host.
    seller_host = os.environ.get("AIWALLET_SELLER_HOST", "127.0.0.1")
    seller_port = int(os.environ.get("AIWALLET_SELLER_PORT", "0")) or _free_port()
    seller_srv = _serve(seller_app, seller_host, seller_port)
    seller_url = f"http://127.0.0.1:{seller_port}"

    # Advertise the seller's public URL in the directory when deployed behind
    # an ingress host (buyers pay the seller directly, so the advertised URL
    # must be reachable from wherever the buyer runs).
    seller_public = os.environ.get("AIWALLET_SELLER_PUBLIC_URL", "").rstrip("/")
    gw_app = build_gateway_app(
        sellers={SELLER_ID: seller_url},
        public_urls={SELLER_ID: seller_public} if seller_public else None,
    )
    gw_host = os.environ.get("AIWALLET_GATEWAY_HOST", "127.0.0.1")
    gw_port = int(os.environ.get("AIWALLET_GATEWAY_PORT", "0")) or _free_port()
    gw_srv = _serve(gw_app, gw_host, gw_port)
    gateway_url = f"http://127.0.0.1:{gw_port}"

    market = X402BuyerClient(Account.create(), f"{gateway_url}/directory",
                             log=lambda *a: None, network=network)
    return AppState(seller_wallet=seller_wallet, seller_url=seller_url,
                    gateway_url=gateway_url, network=network, mode=mode,
                    registry=AgentRegistry(), market=market,
                    servers=[seller_srv, gw_srv], chain=chain)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global state
    state = _bring_up()
    print(f"\n  Agent Payments Console ready — open http://127.0.0.1:8000\n"
          f"  mode:      {state.mode} ({state.network})\n"
          f"  seller:    {state.seller_url}\n"
          f"  gateway:   {state.gateway_url}\n")
    try:
        yield
    finally:
        for srv in state.servers:
            srv.should_exit = True


app = FastAPI(title="Agent Payments Console", lifespan=lifespan)


def _state() -> AppState:
    if state is None:  # pragma: no cover - lifespan guarantees it
        raise HTTPException(503, "service still starting")
    return state


# --------------------------------------------------------------------------- #
# Request models
# --------------------------------------------------------------------------- #
class CreateAgent(BaseModel):
    name: str = ""


class PolicyUpdate(BaseModel):
    max_per_payment_usd: float | None = None
    daily_cap_usd: float | None = None
    allowed_sellers: list[str] = []


class Pay(BaseModel):
    resource: str = "/insight"
    params: dict = {}


class Goal(BaseModel):
    goal: str


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _catalog(s: AppState) -> dict[str, dict]:
    """resource -> directory entry (name, kind, price_usd/pricing, buy_url)."""
    return {svc["resource"]: svc for svc in s.market.discover()}


def _buyer_for(s: AppState, agent) -> X402BuyerClient:
    # Stream each activity line to the gateway too, so the public observer
    # dashboard shows console-driven purchases live.
    return X402BuyerClient(agent.account, f"{s.gateway_url}/directory",
                           log=_poster(s.gateway_url, agent.log),
                           mandate=agent.mandate, network=s.network)


def _events_since(agent, before: int) -> list[dict]:
    return [e.to_json() for e in agent.activity[before:]]


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.get("/api/state")
def get_state():
    s = _state()
    return {
        "mode": s.mode,
        "network": s.network,
        "asset_symbol": "USDC",
        "seller": s.seller_wallet,
        "services": list(_catalog(s).values()),
        # Base URL of a block explorer for this chain, if one is deployed;
        # the UI links settlement tx hashes to it.
        "explorer_url": os.environ.get("EXPLORER_URL", "").rstrip("/"),
    }


@app.post("/api/quote")
def quote(body: Pay):
    s = _state()
    entry = _catalog(s).get(body.resource)
    if entry is None:
        raise HTTPException(404, "no such service")
    try:
        q = s.market.quote(entry["buy_url"], body.params or {})
    except Exception as exc:  # noqa: BLE001 - bad params surface as a 422
        raise HTTPException(422, f"could not price: {exc}")
    return {"price_usd": q["price_usd"], "pay_to": q["pay_to"]}


@app.get("/api/agents")
def list_agents():
    return [a.to_json() for a in _state().registry.list()]


@app.post("/api/agents")
def create_agent(body: CreateAgent):
    s = _state()
    agent = s.registry.create(body.name)
    if s.chain is not None:
        # Throwaway dev chain: bankroll the fresh wallet from the deployer so
        # the agent can actually buy. Real funds never work this way — in live
        # mode the wallet must be funded externally (faucet).
        from apps.chain import fund_wallet

        amount = float(os.environ.get("AGENT_FUND_USD", "100"))
        if amount > 0:
            fund_wallet(s.chain, s.chain.facilitator_key, agent.address, amount)
            agent.log("system", f"funded with ${amount:g} test-USD on {s.chain.network}")
    return agent.to_json()


@app.get("/api/agents/{agent_id}")
def get_agent(agent_id: str):
    agent = _state().registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    return agent.to_json()


@app.put("/api/agents/{agent_id}/policy")
def update_policy(agent_id: str, body: PolicyUpdate):
    agent = _state().registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    agent.mandate.policy = SpendingPolicy(
        max_per_payment_usd=body.max_per_payment_usd,
        daily_cap_usd=body.daily_cap_usd,
        allowed_sellers=[a.lower() for a in body.allowed_sellers if a],
    )
    cap = f"${body.daily_cap_usd:g}" if body.daily_cap_usd is not None else "none"
    mpp = f"${body.max_per_payment_usd:g}" if body.max_per_payment_usd is not None else "none"
    agent.log("system", f"mandate updated — max/payment {mpp}, daily cap {cap}, "
                        f"allowlist {len(agent.mandate.policy.allowed_sellers) or 'any'}")
    return agent.to_json()


@app.post("/api/agents/{agent_id}/pay")
def pay(agent_id: str, body: Pay):
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    entry = _catalog(s).get(body.resource)
    if entry is None:
        raise HTTPException(404, "no such service")

    before = len(agent.activity)
    buyer = _buyer_for(s, agent)
    with agent.payment_lock:
        try:
            outcome = buyer.buy(entry["buy_url"], body.params or {})
        except PaymentDeclined as exc:
            msg = str(exc)
            status = "denied" if msg.startswith("policy:") else "failed"
            return {"status": status, "reason": msg,
                    "events": _events_since(agent, before), "agent": agent.to_json()}
    return {
        "status": "settled",
        "paid_usd": outcome.paid_usd,
        "tx_hash": outcome.tx_hash,
        "resource": outcome.resource,
        "events": _events_since(agent, before),
        "agent": agent.to_json(),
    }


@app.post("/api/agents/{agent_id}/run-goal")
def run_goal_endpoint(agent_id: str, body: Goal):
    """Hand the agent a natural-language goal; Claude pursues it autonomously,
    with the mandate enforced before every signature."""
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "ANTHROPIC_API_KEY is not set — the autonomous "
                                 "agent needs it to reason with Claude.")

    from apps.buyer.autonomous import run_goal

    before = len(agent.activity)
    buyer = _buyer_for(s, agent)
    result = run_goal(goal=body.goal, buyer=buyer,
                      budget_usd=agent.mandate.policy.daily_cap_usd, log=agent.log)
    return {"result": result, "events": _events_since(agent, before),
            "agent": agent.to_json()}


# Static frontend (mounted last so /api/* wins).
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def main():
    import uvicorn

    host = os.environ.get("AIWALLET_HOST", "127.0.0.1")
    port = int(os.environ.get("AIWALLET_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    sys.exit(main())
