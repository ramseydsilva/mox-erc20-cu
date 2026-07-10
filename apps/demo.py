"""One-command launcher for the x402 marketplace demo.

    python -m apps.demo                 # offline: fake facilitator, no network
    MODE=live BUYER_KEY=0x... python -m apps.demo   # settle real USDC on Base Sepolia

Brings up the seller (a real x402 resource server) and our facilitator gateway
(directory + live observer), points an SDK buyer at the gateway, runs one narrated
purchase, and leaves the services up so you can open the observer.

- **offline** (default): a `FakeFacilitatorClient` stubs settlement — no chain, no
  funded wallet, no network. Great for a quick demo or CI.
- **live**: the seller settles through the free `x402.org` facilitator on Base
  Sepolia. The buyer (`BUYER_KEY`) must hold a little testnet USDC (from a faucet);
  the facilitator pays the gas.

With `ANTHROPIC_API_KEY` (or `GOAL`) set, the buyer runs autonomously (Claude
discovers, prices, and books within budget); otherwise it runs a fixed scripted
booking so the demo always works.

``build_topology`` is factored out and facilitator-agnostic so tests drive the
same wiring against a fake facilitator.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from dataclasses import dataclass, field

import requests
import uvicorn
from eth_account import Account

from apps.buyer import X402BuyerClient
from apps.facilitator.app import build_gateway_app
from apps.seller.facilitator_client import DEFAULT_NETWORK, make_facilitator_client
from apps.seller.x402_app import build_x402_seller_app
from market.catalog import insight_service
from market.reservations import LANDING_HTML, RESTAURANT_NAME, restaurant_service

SELLER_ID = "gilded-fork"
# Fixed reservation for the scripted (no-API-key) demo: a Friday dinner for two.
SCRIPTED_RESERVATION = {"date": "2026-07-03", "time": "19:00", "party": "2"}


@dataclass
class Topology:
    buyer: X402BuyerClient
    seller_url: str
    gateway_url: str
    log: object  # log(actor, text) that also streams to the observer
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


def _poster(gateway_url: str, base_log):
    """A log that also streams each line to the gateway's observer feed."""
    def log(actor, text):
        base_log(actor, text)
        try:
            requests.post(f"{gateway_url}/events", json={"actor": actor, "text": text},
                          timeout=2)
        except Exception:  # noqa: BLE001 - the observer is best-effort
            pass
    return log


def build_topology(
    *, seller_wallet: str, buyer_account, services, facilitator,
    network: str = DEFAULT_NETWORK, host: str = "127.0.0.1",
    seller_port: int | None = None, gateway_port: int | None = None,
    log=lambda *a: None, mandate=None,
) -> Topology:
    seller_port = seller_port or _free_port()
    gateway_port = gateway_port or _free_port()

    seller_app = build_x402_seller_app(
        name=RESTAURANT_NAME, wallet=seller_wallet, services=services,
        facilitator=facilitator, network=network, landing_html=LANDING_HTML,
    )
    seller_srv = _serve(seller_app, host, seller_port)
    seller_url = f"http://{host}:{seller_port}"

    gw_app = build_gateway_app(sellers={SELLER_ID: seller_url})
    gw_srv = _serve(gw_app, host, gateway_port)
    gateway_url = f"http://{host}:{gateway_port}"

    post_log = _poster(gateway_url, log)
    buyer = X402BuyerClient(buyer_account, f"{gateway_url}/directory", log=post_log,
                            mandate=mandate, network=network)
    return Topology(buyer=buyer, seller_url=seller_url, gateway_url=gateway_url,
                    log=post_log, _servers=[seller_srv, gw_srv])


def run_demo_purchase(topo: Topology, *, log) -> dict:
    """Drive one purchase. Autonomous if an API key/GOAL is present, else a fixed
    scripted booking so the demo runs with no key."""
    goal = os.environ.get("GOAL")
    if goal or os.environ.get("ANTHROPIC_API_KEY"):
        from apps.buyer.autonomous import run_goal

        goal = goal or ("Book a dinner table for two at a restaurant this Friday "
                        "(2026-07-03) around 7pm, if it costs $40 or less.")
        budget = os.environ.get("BUDGET_USD")
        return run_goal(goal=goal, buyer=topo.buyer,
                        budget_usd=float(budget) if budget else 40, log=log)

    log("agent", "no API key — running the scripted booking")
    services = {s["resource"]: s for s in topo.buyer.discover()}
    outcome = topo.buyer.buy(services["/reserve"]["buy_url"], SCRIPTED_RESERVATION)
    log("agent", f"booked — paid ${outcome.paid_usd:g}, "
                 f"confirmation {outcome.resource.get('confirmation')}")
    return {"status": "completed", "summary": "scripted booking done"}


def main():
    mode = os.environ.get("MODE", "offline")

    def console(actor, text):
        print(f"  [{actor:11}] {text}")

    print(f"Bringing up the x402 marketplace demo ({mode})…")
    if mode == "chain":
        from apps.chain import chain_settings_from_env, fund_wallet, make_chain_facilitator

        chain = chain_settings_from_env()
        network = chain.network
        facilitator = make_chain_facilitator(chain)
    else:
        chain = None
        network = os.environ.get("NETWORK", DEFAULT_NETWORK)
        facilitator = make_facilitator_client(mode, network=network,
                                              url=os.environ.get("FACILITATOR_URL"))
    seller_wallet = os.environ.get("SELLER_WALLET") or Account.create().address
    if mode == "live":
        buyer_account = Account.from_key(os.environ["BUYER_KEY"])  # must hold testnet USDC
    elif mode == "chain":
        # Bring your own funded key, or let the deployer bankroll a fresh one.
        key = os.environ.get("BUYER_KEY")
        buyer_account = Account.from_key(key) if key else Account.create()
        if not key:
            fund_wallet(chain, chain.facilitator_key, buyer_account.address, 100.0)
            console("system", f"funded buyer {buyer_account.address} with $100 test-USD")
    else:
        buyer_account = Account.create()

    topo = build_topology(
        seller_wallet=seller_wallet, buyer_account=buyer_account,
        services=[insight_service(), restaurant_service()],
        facilitator=facilitator, network=network, log=console,
    )

    print(f"""
  mode         : {mode}   (network {network})
  seller       : {topo.seller_url}  (receives USDC at {seller_wallet})
  facilitator  : {topo.gateway_url}  (directory + observer; not in the funds path)
  buyer        : {buyer_account.address}

  ▶ Observer dashboard:  {topo.gateway_url}/
""")

    print("Running a demo purchase — watch the observer:\n")
    result = run_demo_purchase(topo, log=topo.log)
    print(f"\n  result: {result['status']} — {result.get('summary')}")

    print(f"\nServices are still up. Open {topo.gateway_url}/ to explore, or run\n"
          f"  FACILITATOR_URL unset; point a buyer at {topo.gateway_url}/directory\n"
          "Press Ctrl-C to stop.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nshutting down…")
    finally:
        topo.stop()


if __name__ == "__main__":
    main()
