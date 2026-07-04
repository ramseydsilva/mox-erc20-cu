"""One-command launcher for the three-party topology demo.

    python -m apps.demo

Brings up the whole exchange on your machine: starts anvil (if not already
running), deploys the SNEK token, funds a fresh buyer wallet, then starts the
**seller** and **facilitator** services (each on its own thread) and points a
**buyer** at the facilitator. Finally it runs one narrated purchase so you can
watch buyer → facilitator → seller settle end to end, and leaves the services up
so you can open the observer dashboard at the facilitator URL.

If ``ANTHROPIC_API_KEY`` (or ``GOAL``) is set, the buyer runs autonomously —
Claude discovers, prices, and books to meet the goal. Otherwise it runs a fixed
scripted purchase (books a table at The Gilded Fork) so the demo works with no
API key.

``build_topology`` is factored out and chain-agnostic so tests can drive the
same wiring against a FakeChainClient.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from dataclasses import dataclass, field

import uvicorn
from eth_account import Account

from apps.buyer import BuyerClient
from apps.facilitator import build_facilitator_app
from apps.seller import build_seller_app
from market import Web3ChainClient, insight_service
from market import restaurant

ONE = 10**18
RPC_URL = "http://127.0.0.1:8545"
INITIAL_SUPPLY = 1_000_000 * ONE
FUND_SNEK = 100  # how much the demo buyer starts with

# anvil's deterministic dev keys (accounts 0, 1, 2).
DEPLOYER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SELLER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
FACILITATOR_KEY = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"

SELLER_ID = "gilded-fork"


@dataclass
class Topology:
    chain: object
    token: str
    buyer: BuyerClient
    seller_url: str
    facilitator_url: str
    _servers: list = field(default_factory=list)

    def stop(self) -> None:
        for srv in self._servers:
            srv.should_exit = True


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(app, host: str, port: int):
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server
        time.sleep(0.05)
    raise RuntimeError("service did not start")


def build_topology(
    *,
    chain,
    token: str,
    seller_wallet: str,
    facilitator_wallet: str,
    buyer_account,
    eip712_name: str,
    services,
    host: str = "127.0.0.1",
    seller_port: int | None = None,
    facilitator_port: int | None = None,
    log=lambda *a: None,
) -> Topology:
    """Start the seller + facilitator services and wire a buyer at the facilitator.
    Chain-agnostic: pass a Web3ChainClient (live) or a FakeChainClient (tests).
    Funding the buyer is the caller's job."""
    seller_port = seller_port or _free_port()
    facilitator_port = facilitator_port or _free_port()

    seller_app = build_seller_app(
        name=restaurant.RESTAURANT_NAME, wallet=seller_wallet, token=token,
        chain_id=chain.chain_id, services=services, eip712_name=eip712_name,
    )
    seller_srv = _serve(seller_app, host, seller_port)
    seller_url = f"http://{host}:{seller_port}"

    fac_app = build_facilitator_app(
        chain=chain, facilitator_wallet=facilitator_wallet,
        sellers={SELLER_ID: seller_url}, token=token,
    )
    fac_srv = _serve(fac_app, host, facilitator_port)
    facilitator_url = f"http://{host}:{facilitator_port}"

    buyer = BuyerClient(buyer_account, facilitator_url, log=log)
    return Topology(chain=chain, token=token, buyer=buyer, seller_url=seller_url,
                    facilitator_url=facilitator_url, _servers=[seller_srv, fac_srv])


# Fixed reservation for the scripted (no-API-key) demo: a Friday dinner for two.
SCRIPTED_RESERVATION = {"date": "2026-07-03", "time": "19:00", "party": 2}


def run_demo_purchase(topo: Topology, *, log) -> dict:
    """Drive one purchase through the topology. Autonomous if an API key/GOAL is
    present, otherwise a fixed scripted booking so the demo runs offline."""
    goal = os.environ.get("GOAL")
    if goal or os.environ.get("ANTHROPIC_API_KEY"):
        from apps.buyer.autonomous import run_goal

        goal = goal or ("Book a dinner table for two at a restaurant this Friday "
                        "(2026-07-03) around 7pm, if it costs 40 SNEK or less.")
        budget = os.environ.get("BUDGET_SNEK")
        return run_goal(goal=goal, buyer=topo.buyer,
                        budget_snek=float(budget) if budget else 40, log=log)

    log("agent", "no API key — running the scripted booking")
    outcome = topo.buyer.buy(f"/buy/{SELLER_ID}/reserve", SCRIPTED_RESERVATION)
    log("agent", f"booked — paid {outcome.paid_amount // ONE} SNEK, "
                 f"confirmation {outcome.resource.get('confirmation')}")
    return {"status": "completed", "summary": "scripted booking done"}


def _ensure_anvil():
    with socket.socket() as s:
        s.settimeout(0.3)
        if s.connect_ex(("127.0.0.1", 8545)) == 0:
            return None  # already up; don't manage it
    import subprocess

    proc = subprocess.Popen(["anvil", "--silent"], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    for _ in range(50):
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", 8545)) == 0:
                return proc
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("anvil did not start; is it installed and on PATH?")


def main():
    def log(actor, text):
        print(f"  [{actor:11}] {text}")

    print("Bringing up the three-party topology…")
    anvil = _ensure_anvil()
    chain = Web3ChainClient(RPC_URL)
    deployer = chain.add_account(DEPLOYER_KEY)
    seller_wallet = chain.add_account(SELLER_KEY)
    facilitator_wallet = chain.add_account(FACILITATOR_KEY)
    token = chain.deploy_token(deployer, INITIAL_SUPPLY)
    eip712_name = chain.eip712_domain_name(token)

    buyer_account = Account.create()
    topo = build_topology(
        chain=chain, token=token, seller_wallet=seller_wallet,
        facilitator_wallet=facilitator_wallet, buyer_account=buyer_account,
        eip712_name=eip712_name,
        services=[insight_service(), restaurant.restaurant_service()], log=log,
    )
    chain.transfer(token, deployer, buyer_account.address, FUND_SNEK * ONE)

    print(f"""
  SNEK token   : {token}
  seller       : {topo.seller_url}  (wallet {seller_wallet})
  facilitator  : {topo.facilitator_url}  (settles + pays gas)
  buyer        : {buyer_account.address}  (funded {FUND_SNEK} SNEK, 0 ETH)

  ▶ Observer dashboard:  {topo.facilitator_url}/
""")

    print("Running a demo purchase — watch the observer:\n")
    result = run_demo_purchase(topo, log=log)
    print(f"\n  result: {result['status']} — {result.get('summary')}")

    print(f"\nServices are still up. Open {topo.facilitator_url}/ to explore, or run\n"
          f"  FACILITATOR_URL={topo.facilitator_url} GOAL='...' python -m apps.buyer\n"
          "Press Ctrl-C to stop.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nshutting down…")
    finally:
        topo.stop()
        if anvil is not None:
            anvil.terminate()


if __name__ == "__main__":
    main()
