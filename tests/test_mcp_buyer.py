"""The buyer MCP server's tool functions, offline (fake facilitator)."""

import socket
import threading
import time

import pytest
import uvicorn
from eth_account import Account

from apps.buyer import Mandate, SpendingPolicy, X402BuyerClient
from apps.chain import ANVIL_KEY_0, ChainSettings
from apps.mcp_buyer import BuyerSession, do_buy, wallet_info
from apps.seller.x402_app import build_x402_seller_app
from apps.testing import FakeFacilitatorClient
from market.catalog import insight_service

NET = "eip155:84532"


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(app, port):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            return srv
        time.sleep(0.05)
    raise RuntimeError("server did not start")


@pytest.fixture
def seller():
    wallet = Account.create().address
    app = build_x402_seller_app(
        name="The Gilded Fork", wallet=wallet,
        services=[insight_service()],
        facilitator=FakeFacilitatorClient(NET), network=NET,
    )
    port = _free_port()
    srv = _serve(app, port)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.should_exit = True


def _session(seller_base, policy) -> BuyerSession:
    mandate = Mandate(policy)
    buyer = X402BuyerClient(Account.create(), seller_base + "/services",
                            log=lambda *a: None, mandate=mandate, network=NET)
    settings = ChainSettings(network=NET, rpc_url="http://127.0.0.1:1",  # no RPC
                             token_address="0x" + "0" * 40, token_name="x",
                             token_version="1", token_decimals=6,
                             facilitator_key=ANVIL_KEY_0)
    return BuyerSession(buyer=buyer, mandate=mandate, settings=settings,
                        explorer_url="https://x.example", faucet_url="")


def test_buy_settles_and_links_explorer(seller):
    s = _session(seller, SpendingPolicy(max_per_payment_usd=20, daily_cap_usd=50))
    out = do_buy(s, seller + "/insight", None)
    assert out["status"] == "settled"
    assert out["paid_usd"] == 10.0
    assert out["explorer_tx"] == f"https://x.example/tx/{out['tx_hash']}"
    assert out["resource"]["report"]

    info = wallet_info(s)
    assert info["mandate"]["spent_usd"] == 10.0
    assert info["mandate"]["source"] == "local (self-governed)"
    assert info["balance_usd"] is None  # RPC unreachable is non-fatal


def test_mandate_denial_is_structured_not_an_exception(seller):
    s = _session(seller, SpendingPolicy(max_per_payment_usd=5))
    out = do_buy(s, seller + "/insight", None)
    assert out["status"] == "denied_by_mandate"
    assert "exceeds max per payment" in out["reason"]
    assert s.mandate.spent_usd == 0.0
