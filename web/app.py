"""FastAPI backend for the Agent Payments Console.

One-command bring-up: starting this app launches anvil (if not already up),
deploys the SNEK token, and runs the x402 seller service in-process. The
operator just opens the browser.

    uv run python -m web.app          # then open http://127.0.0.1:8000

Everything chain-related reuses the existing ``x402`` package; this module only
adds the registration/mandate layer and the HTTP surface.
"""

from __future__ import annotations

import math
import os
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from urllib.parse import urlencode

from web.agents import ONE, AgentRegistry, SpendingPolicy
from market import restaurant
from market.buyer_agent import BuyerAgent, PaymentDeclined
from market.chain import Web3ChainClient
from market.seller_agent import (
    RESOURCE_PATH,
    SellerConfig,
    SellerServer,
    insight_service,
)

RPC_URL = "http://127.0.0.1:8545"
INITIAL_SUPPLY = 1_000_000 * ONE  # generous faucet supply for the demo
STATIC_DIR = Path(__file__).resolve().parent / "static"

# anvil's deterministic dev keys (accounts 0 and 1).
DEPLOYER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SELLER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


@dataclass
class AppState:
    chain: Web3ChainClient
    token: str
    deployer: str
    seller_wallet: str
    seller_config: SellerConfig
    seller_server: SellerServer
    registry: AgentRegistry
    anvil: subprocess.Popen | None  # set only if we started it


state: AppState | None = None


# ---------------------------------------------------------------------------
# Bring-up / teardown
# ---------------------------------------------------------------------------
def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def _ensure_anvil() -> subprocess.Popen | None:
    if _port_open("127.0.0.1", 8545):
        return None  # already running; don't manage it
    proc = subprocess.Popen(
        ["anvil", "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    for _ in range(50):
        if _port_open("127.0.0.1", 8545):
            return proc
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("anvil did not start; is it installed and on PATH?")


def _bring_up() -> AppState:
    anvil = _ensure_anvil()
    chain = Web3ChainClient(RPC_URL)
    deployer = chain.add_account(DEPLOYER_KEY)
    seller_wallet = chain.add_account(SELLER_KEY)
    token = chain.deploy_token(deployer, INITIAL_SUPPLY)
    eip712_name = chain.eip712_domain_name(token)
    config = SellerConfig(
        chain, token, seller_wallet, asset_symbol="SNEK", eip712_name=eip712_name,
        services=[insight_service(), restaurant.restaurant_service()],
        landing_html=restaurant.LANDING_HTML,
    )
    server = SellerServer(config, log=lambda *a: None).start()
    return AppState(
        chain=chain,
        token=token,
        deployer=deployer,
        seller_wallet=seller_wallet,
        seller_config=config,
        seller_server=server,
        registry=AgentRegistry(),
        anvil=anvil,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    global state
    state = _bring_up()
    print(f"\n  Agent Payments Console ready — open http://127.0.0.1:8000\n"
          f"  SNEK token: {state.token}\n"
          f"  seller:     {state.seller_server.base_url}{RESOURCE_PATH}\n")
    try:
        yield
    finally:
        state.seller_server.stop()
        if state.anvil is not None:
            state.anvil.terminate()


app = FastAPI(title="Agent Payments Console", lifespan=lifespan)


def _state() -> AppState:
    if state is None:  # pragma: no cover - lifespan guarantees it
        raise HTTPException(503, "service still starting")
    return state


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class CreateAgent(BaseModel):
    name: str = ""


class Fund(BaseModel):
    amount: float  # in SNEK


class PolicyUpdate(BaseModel):
    max_per_payment: float  # SNEK
    daily_cap: float  # SNEK
    allowed_sellers: list[str] = []
    validity_seconds: int = 600


class Pay(BaseModel):
    resource: str = RESOURCE_PATH
    params: dict = {}


class Goal(BaseModel):
    goal: str


# ---------------------------------------------------------------------------
# Views / helpers
# ---------------------------------------------------------------------------
def _to_wei(snek: float) -> int:
    return int(round(snek * ONE))


def _service_path(resource: str, params: dict | None) -> str:
    """Build the resource path with a query string from params (drops blanks)."""
    clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    return f"{resource}?{urlencode(clean)}" if clean else resource


def _services_payload(s: AppState) -> list[dict]:
    """The marketplace: one entry per service the seller hosts."""
    services = []
    for resource, svc in s.seller_config.services.items():
        entry = {"id": resource.strip("/"), "resource": resource,
                 "name": svc.name, "seller": s.seller_wallet}
        if resource == restaurant.RESERVE_PATH:
            entry["kind"] = "restaurant"
            entry["pricing"] = restaurant.pricing_rules()
        else:
            amount, desc = svc.quote({})  # flat-priced service
            entry["kind"] = "insight"
            entry["price_snek"] = amount / ONE
            entry["description"] = desc
        services.append(entry)
    return services


def _agent_view(agent) -> dict:
    s = _state()
    data = agent.to_json()
    data["balances"] = {
        "snek": s.chain.balance_of(s.token, agent.address),
        "eth": s.chain.native_balance(agent.address),
    }
    return data


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/api/state")
def get_state():
    s = _state()
    return {
        "network": "anvil-local",
        "chain_id": s.chain.chain_id,
        "token": s.token,
        "asset_symbol": "SNEK",
        "faucet_balance": s.chain.balance_of(s.token, s.deployer),
        "seller": s.seller_wallet,
        "services": _services_payload(s),
    }


@app.post("/api/quote")
def quote(body: Pay):
    """Price a service for the given params without paying (for UI previews)."""
    s = _state()
    svc = s.seller_config.services.get(body.resource)
    if svc is None:
        raise HTTPException(404, "no such service")
    try:
        amount, desc = svc.quote(body.params or {})
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, f"invalid parameters: {exc}")
    return {"price_snek": amount / ONE, "price_wei": amount, "description": desc}


@app.get("/api/agents")
def list_agents():
    return [_agent_view(a) for a in _state().registry.list()]


@app.post("/api/agents")
def create_agent(body: CreateAgent):
    agent = _state().registry.create(body.name)
    return _agent_view(agent)


@app.get("/api/agents/{agent_id}")
def get_agent(agent_id: str):
    agent = _state().registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    return _agent_view(agent)


@app.post("/api/agents/{agent_id}/fund")
def fund_agent(agent_id: str, body: Fund):
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    if not math.isfinite(body.amount) or body.amount < 0:
        raise HTTPException(422, "fund amount must be a finite, non-negative number")
    wei = _to_wei(body.amount)
    s.chain.transfer(s.token, s.deployer, agent.address, wei)
    agent.log("system", f"funded with {body.amount:g} SNEK (still 0 ETH — gasless)")
    return _agent_view(agent)


@app.put("/api/agents/{agent_id}/policy")
def update_policy(agent_id: str, body: PolicyUpdate):
    agent = _state().registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    agent.policy = SpendingPolicy(
        max_per_payment=_to_wei(body.max_per_payment),
        daily_cap=_to_wei(body.daily_cap),
        allowed_sellers=[a.lower() for a in body.allowed_sellers if a],
        validity_seconds=body.validity_seconds,
    )
    agent.log(
        "system",
        f"mandate updated — max/payment {body.max_per_payment:g}, "
        f"daily cap {body.daily_cap:g} SNEK, "
        f"allowlist {len(agent.policy.allowed_sellers) or 'any'}",
    )
    return _agent_view(agent)


def _run_purchase(s: AppState, agent, path: str, emit) -> dict:
    """Execute one x402 purchase for an agent, enforcing the mandate before
    signing. ``emit(actor, text)`` logs each step. Shared by the /pay endpoint
    and the autonomous agent loop. Returns a result dict (no events list)."""

    def guard(requirements):
        decision = s.registry.evaluate(agent, requirements)
        if decision.allowed:
            emit("policy", "approved by mandate")
            return None
        emit("policy", f"DENIED by mandate: {decision.reason}")
        return decision.reason

    buyer = BuyerAgent(
        agent.account,
        log=emit,
        validity_seconds=agent.policy.validity_seconds,
        payment_guard=guard,
    )
    # Serialize this agent's payments: the mandate check (which reads `spent`)
    # and `record_spend` happen under one lock, so two concurrent buys can't
    # both pass evaluation and overshoot the daily cap.
    with agent.payment_lock:
        try:
            outcome = buyer.fetch(s.seller_server.base_url, path)
        except PaymentDeclined as exc:
            msg = str(exc)
            status = "denied" if msg.startswith("policy:") else "failed"
            return {"status": status, "reason": msg}

        s.registry.record_spend(agent, outcome.paid_amount)
    agent.last_payment_header = buyer.last_payment_header
    agent.last_payment_path = path  # for the replay demo (same resource+query)
    emit("seller", f"submitted authorization on-chain, paid gas "
         f"(tx {outcome.tx_hash[:12]}…)")
    return {
        "status": "settled",
        "tx_hash": outcome.tx_hash,
        "paid_amount": outcome.paid_amount,
        "resource": outcome.resource,
    }


@app.post("/api/agents/{agent_id}/pay")
def pay(agent_id: str, body: Pay):
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")

    events: list[dict] = []

    def emit(actor: str, text: str) -> None:
        events.append(agent.log(actor, text).to_json())

    path = _service_path(body.resource, body.params)
    result = _run_purchase(s, agent, path, emit)
    return {**result, "events": events, "agent": _agent_view(agent)}


@app.post("/api/agents/{agent_id}/run-goal")
def run_goal_endpoint(agent_id: str, body: Goal):
    """Hand the agent a natural-language goal and let Claude pursue it
    autonomously — deciding what to buy and paying, with the mandate enforced
    before every signature."""
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(
            503,
            "ANTHROPIC_API_KEY is not set — the autonomous agent needs it to "
            "reason with Claude. Set it in the server environment.",
        )

    def services_fn() -> dict:
        return {"services": _services_payload(s)}

    def status_fn() -> dict:
        balance = s.chain.balance_of(s.token, agent.address)
        p = agent.policy
        return {
            "balance_snek": balance / ONE,
            "eth": s.chain.native_balance(agent.address),
            "spent_snek": agent.spent / ONE,
            "mandate": {
                "max_per_payment_snek": p.max_per_payment / ONE,
                "daily_cap_snek": p.daily_cap / ONE,
                "remaining_today_snek": max(p.daily_cap - agent.spent, 0) / ONE,
                "allowed_sellers": p.allowed_sellers or "any",
            },
        }

    def buy_fn(resource: str, params: dict | None = None) -> dict:
        result = _run_purchase(s, agent, _service_path(resource, params), agent.log)
        out = {"status": result["status"]}
        if "reason" in result:
            out["reason"] = result["reason"]
        if result["status"] == "settled":
            out["paid_snek"] = result["paid_amount"] / ONE
            out["resource"] = result["resource"]
        return out

    from web.autonomous import run_goal

    result = run_goal(
        goal=body.goal,
        services_fn=services_fn,
        status_fn=status_fn,
        buy_fn=buy_fn,
        log=agent.log,
    )
    return {"result": result, "agent": _agent_view(agent)}


@app.post("/api/agents/{agent_id}/replay")
def replay(agent_id: str, body: Pay):
    s = _state()
    agent = s.registry.get(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    if not agent.last_payment_header or not agent.last_payment_path:
        raise HTTPException(400, "agent has no prior payment to replay")

    # Replay to the SAME resource+query the payment was for, so the rejection is
    # the on-chain "authorization already used" (replay) guard, not a price/amount
    # mismatch from a different service.
    resp = requests.get(
        s.seller_server.base_url + agent.last_payment_path,
        headers={"X-PAYMENT": agent.last_payment_header},
        timeout=10,
    )
    # The seller normally returns JSON, but on an unexpected failure (HTML error
    # page, empty body) fall back to the raw text instead of 500-ing the demo.
    try:
        reason = resp.json().get("error", "")
    except ValueError:
        reason = (resp.text or "").strip()[:200]
    events = [agent.log(
        "seller",
        f"replay attempt → HTTP {resp.status_code}: {reason}"
        if resp.status_code != 200 else "replay unexpectedly accepted",
    ).to_json()]
    return {
        "status": "rejected" if resp.status_code != 200 else "accepted",
        "http_status": resp.status_code,
        "reason": reason,
        "events": events,
        "agent": _agent_view(agent),
    }


# Static frontend (mounted last so /api/* wins).
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def main():
    import uvicorn

    # Bind to 0.0.0.0 in a container (set AIWALLET_HOST=0.0.0.0); defaults to
    # localhost for local runs.
    host = os.environ.get("AIWALLET_HOST", "127.0.0.1")
    port = int(os.environ.get("AIWALLET_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    sys.exit(main())
