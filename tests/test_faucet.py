"""The SNEK faucet against a real local anvil (skipped without the binary)."""

import os
import shutil
import socket
import subprocess
import time

import pytest
from eth_account import Account
from fastapi.testclient import TestClient

from apps.chain import ChainSettings, token_balance_usd
from apps.faucet import build_faucet_app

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


@pytest.fixture(scope="module")
def chain():
    port = _free_port()
    proc = subprocess.Popen([ANVIL, "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rpc = f"http://127.0.0.1:{port}"
    try:
        from web3 import Web3

        w3 = Web3(Web3.HTTPProvider(rpc))
        for _ in range(100):
            if w3.is_connected():
                break
            time.sleep(0.05)

        from apps.chain import ANVIL_KEY_0
        from script.setup_chain import deploy_token

        token = deploy_token(rpc, ANVIL_KEY_0)
        yield ChainSettings(network="eip155:31337", rpc_url=rpc,
                            token_address=token, token_name="snek_token",
                            token_version="1", token_decimals=18,
                            facilitator_key=ANVIL_KEY_0)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_drip_and_cooldown(chain):
    from apps.chain import ANVIL_KEY_0

    app = build_faucet_app(chain, faucet_key=ANVIL_KEY_0, drip_usd=50,
                           cooldown_s=300, explorer_url="https://x.example")
    client = TestClient(app)
    wallet = Account.create().address

    r = client.post("/api/drip", json={"address": wallet})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dripped_usd"] == 50
    assert body["balance_usd"] == 50.0
    assert body["tx_hash"].startswith("0x")
    assert body["explorer_tx"] == f"https://x.example/tx/{body['tx_hash']}"
    assert token_balance_usd(chain, wallet) == 50.0

    # Same address again -> cooldown (and same client IP blocks a new address).
    assert client.post("/api/drip", json={"address": wallet}).status_code == 429
    other = Account.create().address
    assert client.post("/api/drip", json={"address": other}).status_code == 429


def test_rejects_garbage_address(chain):
    from apps.chain import ANVIL_KEY_0

    app = build_faucet_app(chain, faucet_key=ANVIL_KEY_0, drip_usd=50, cooldown_s=300)
    client = TestClient(app)
    assert client.post("/api/drip", json={"address": "not-an-address"}).status_code == 400
    assert client.get("/").status_code == 200
