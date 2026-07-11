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
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import FastAPI, HTTPException, Request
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
    # When set, register an *external* agent by wallet address — the console
    # governs its mandate; the agent keeps its own key (see /api/auth).
    address: str = ""


class PolicyUpdate(BaseModel):
    max_per_payment_usd: float | None = None
    daily_cap_usd: float | None = None
    allowed_sellers: list[str] = []
    # Mandate lifetime in hours from now (None = no expiry) and a
    # human-readable purpose shown wherever the mandate is displayed.
    expires_in_hours: float | None = None
    intent: str | None = None


class AuthChallenge(BaseModel):
    address: str


class AuthVerify(BaseModel):
    address: str
    signature: str


class SpendReport(BaseModel):
    price_usd: float
    resource: str = ""
    tx_hash: str = ""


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
    if agent.external:
        raise HTTPException(409, "external agent — its key lives with the agent; "
                                 "purchases run on the agent's side (e.g. the MCP buyer)")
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


# --------------------------------------------------------------------------- #
# Agent auth (wallet signature) — the control-plane handshake for EXTERNAL
# agents. The agent proves control of its payment key by signing a one-time
# nonce; the session token then scopes /api/agents/me/*. Humans never use
# this — the operator UI sits behind SSO at the proxy.
# --------------------------------------------------------------------------- #
_AUTH_LOCK = threading.Lock()
_CHALLENGES: dict[str, tuple[str, float]] = {}  # address -> (nonce, expires_at)
_TOKENS: dict[str, str] = {}  # bearer token -> address
CHALLENGE_TTL_S = 300


def _auth_message(address: str, nonce: str) -> str:
    return f"ai-wallet agent auth\naddress: {address.lower()}\nnonce: {nonce}"


@app.post("/api/auth/challenge")
def auth_challenge(body: AuthChallenge):
    address = body.address.strip()
    if not (address.startswith("0x") and len(address) == 42):
        raise HTTPException(400, "address must be a 0x… EVM address")
    nonce = secrets.token_hex(16)
    with _AUTH_LOCK:
        _CHALLENGES[address.lower()] = (nonce, time.time() + CHALLENGE_TTL_S)
    return {"nonce": nonce, "message": _auth_message(address, nonce)}


@app.post("/api/auth/verify")
def auth_verify(body: AuthVerify):
    with _AUTH_LOCK:
        entry = _CHALLENGES.pop(body.address.lower(), None)  # one-time use
    if entry is None or time.time() > entry[1]:
        raise HTTPException(401, "no valid challenge for this address — request a new one")
    message = _auth_message(body.address, entry[0])
    try:
        recovered = Account.recover_message(encode_defunct(text=message),
                                            signature=body.signature)
    except Exception:  # noqa: BLE001 - any malformed signature is a 401
        raise HTTPException(401, "malformed signature") from None
    if recovered.lower() != body.address.lower():
        raise HTTPException(401, "signature does not match the address")
    token = secrets.token_urlsafe(32)
    with _AUTH_LOCK:
        _TOKENS[token] = body.address.lower()
    return {"token": token}


def _agent_from_token(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    with _AUTH_LOCK:
        address = _TOKENS.get(token)
    if not address:
        raise HTTPException(401, "invalid agent token — re-authenticate via /api/auth")
    agent = _state().registry.get_by_address(address)
    if agent is None:
        raise HTTPException(410, "no mandate for this wallet — it may have been revoked")
    return agent


@app.get("/api/agents/me/mandate")
def my_mandate(request: Request):
    """The authenticated agent's current mandate — fetched fresh before every
    purchase so grants, tightenings, and revocations take effect immediately."""
    agent = _agent_from_token(request)
    p = agent.mandate.policy
    return {
        "agent_id": agent.id,
        "name": agent.name,
        "policy": {
            "max_per_payment_usd": p.max_per_payment_usd,
            "daily_cap_usd": p.daily_cap_usd,
            "allowed_sellers": p.allowed_sellers,
            "expires_at": p.expires_at,
            "intent": p.intent,
        },
        "spent_usd": agent.mandate.spent_usd,
    }


@app.post("/api/agents/me/spend")
def report_spend(body: SpendReport, request: Request):
    """The agent reports a settlement so the console's tally (the authoritative
    one for the daily cap) and audit trail stay current."""
    agent = _agent_from_token(request)
    with agent.payment_lock:
        agent.mandate.record(body.price_usd)
    tx = f" · tx {body.tx_hash}" if body.tx_hash else ""
    agent.log("buyer", f"paid ${body.price_usd:g} for "
                       f"{body.resource or 'a service'}{tx} (agent-side purchase)")
    return {"spent_usd": agent.mandate.spent_usd}


@app.get("/api/agents")
def list_agents():
    return [a.to_json() for a in _state().registry.list()]


@app.post("/api/agents")
def create_agent(body: CreateAgent):
    s = _state()
    if body.address:
        address = body.address.strip()
        if not (address.startswith("0x") and len(address) == 42):
            raise HTTPException(400, "address must be a 0x… EVM address")
        try:
            return s.registry.register_external(body.name, address).to_json()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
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


@app.delete("/api/agents/{agent_id}")
def revoke_agent(agent_id: str):
    agent = _state().registry.revoke(agent_id)
    if agent is None:
        raise HTTPException(404, "no such agent")
    return {"revoked": agent_id, "address": agent.address}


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
        expires_at=(time.time() + body.expires_in_hours * 3600
                    if body.expires_in_hours is not None else None),
        intent=body.intent or None,
    )
    cap = f"${body.daily_cap_usd:g}" if body.daily_cap_usd is not None else "none"
    mpp = f"${body.max_per_payment_usd:g}" if body.max_per_payment_usd is not None else "none"
    expiry = (f", expires in {body.expires_in_hours:g}h"
              if body.expires_in_hours is not None else "")
    intent = f", intent: {body.intent!r}" if body.intent else ""
    agent.log("system", f"mandate updated — max/payment {mpp}, daily cap {cap}, "
                        f"allowlist {len(agent.mandate.policy.allowed_sellers) or 'any'}"
                        f"{expiry}{intent}")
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
