"""MODE=chain end-to-end: real EIP-3009 settlement on a throwaway local anvil.

Unlike the rest of the suite (hermetic, FakeFacilitatorClient), this spins up a
real chain: anvil + the SNEK token + the SDK's own facilitator settling
``transferWithAuthorization`` on it. Skipped when the ``anvil`` binary isn't
installed (``curl -L https://foundry.paradigm.xyz | bash && foundryup``).
"""

import os
import shutil
import socket
import subprocess
import threading
import time

import pytest
import uvicorn
from eth_account import Account

from apps.buyer import Mandate, SpendingPolicy, X402BuyerClient
from apps.chain import ChainSettings, fund_wallet, make_chain_facilitator, token_balance_usd
from apps.seller.x402_app import build_x402_seller_app
from market.catalog import insight_service

ANVIL = shutil.which("anvil") or (
    os.path.expanduser("~/.foundry/bin/anvil")
    if os.path.exists(os.path.expanduser("~/.foundry/bin/anvil")) else None)

pytestmark = pytest.mark.skipif(ANVIL is None, reason="anvil not installed")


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


@pytest.fixture(scope="module")
def chain():
    port = _free_port()
    chain_id = 31337
    proc = subprocess.Popen([ANVIL, "--port", str(port), "--chain-id", str(chain_id)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rpc = f"http://127.0.0.1:{port}"
    try:
        from web3 import Web3

        w3 = Web3(Web3.HTTPProvider(rpc))
        for _ in range(100):
            if w3.is_connected():
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("anvil did not start")

        from apps.chain import ANVIL_KEY_0
        from script.setup_chain import deploy_token

        token = deploy_token(rpc, ANVIL_KEY_0)
        yield ChainSettings(network=f"eip155:{chain_id}", rpc_url=rpc,
                            token_address=token, token_name="snek_token",
                            token_version="1", token_decimals=18,
                            facilitator_key=ANVIL_KEY_0)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_settles_on_chain_for_real(chain):
    facilitator = make_chain_facilitator(chain)  # also registers the network
    seller_wallet = Account.create().address
    app = build_x402_seller_app(
        name="The Gilded Fork", wallet=seller_wallet,
        services=[insight_service()], facilitator=facilitator,
        network=chain.network,
    )
    port = _free_port()
    srv = _serve(app, port)
    try:
        buyer_account = Account.create()
        fund_wallet(chain, chain.facilitator_key, buyer_account.address, 50.0)
        mandate = Mandate(SpendingPolicy(max_per_payment_usd=20, daily_cap_usd=40))
        buyer = X402BuyerClient(buyer_account, f"http://127.0.0.1:{port}/services",
                                log=lambda *a: None, mandate=mandate,
                                network=chain.network)

        outcome = buyer.buy(f"http://127.0.0.1:{port}/insight")

        assert outcome.paid_usd == 10.0
        assert outcome.resource["report"]
        # Settlement really happened on the chain: USDC-alike moved.
        assert token_balance_usd(chain, seller_wallet) == 10.0
        assert token_balance_usd(chain, buyer_account.address) == 40.0
        assert mandate.spent_usd == 10.0
        # And the tx hash is a real receipt, not a synthetic one.
        from web3 import Web3

        w3 = Web3(Web3.HTTPProvider(chain.rpc_url))
        receipt = w3.eth.get_transaction_receipt(outcome.tx_hash)
        assert receipt["status"] == 1
    finally:
        srv.should_exit = True


def test_denied_by_mandate_never_touches_the_chain(chain):
    facilitator = make_chain_facilitator(chain)
    seller_wallet = Account.create().address
    app = build_x402_seller_app(
        name="The Gilded Fork", wallet=seller_wallet,
        services=[insight_service()], facilitator=facilitator,
        network=chain.network,
    )
    port = _free_port()
    srv = _serve(app, port)
    try:
        buyer_account = Account.create()
        fund_wallet(chain, chain.facilitator_key, buyer_account.address, 50.0)
        mandate = Mandate(SpendingPolicy(max_per_payment_usd=5))  # $10 > $5
        buyer = X402BuyerClient(buyer_account, f"http://127.0.0.1:{port}/services",
                                log=lambda *a: None, mandate=mandate,
                                network=chain.network)

        from apps.buyer import PaymentDeclined

        with pytest.raises(PaymentDeclined):
            buyer.buy(f"http://127.0.0.1:{port}/insight")

        assert token_balance_usd(chain, seller_wallet) == 0.0
        assert token_balance_usd(chain, buyer_account.address) == 50.0
    finally:
        srv.should_exit = True
