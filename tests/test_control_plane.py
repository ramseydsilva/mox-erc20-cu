"""The console as mandate control plane (#27): external agents, the
wallet-signature auth handshake, agent-facing mandate API, and the MCP buyer's
RemoteMandate — all offline via the console's TestClient."""

import time

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from apps.buyer import Mandate, SpendingPolicy
from apps.mcp_buyer import RemoteMandate
from web.app import app


def _handshake(client, account) -> str:
    ch = client.post("/api/auth/challenge", json={"address": account.address}).json()
    sig = account.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    r = client.post("/api/auth/verify",
                    json={"address": account.address,
                          "signature": "0x" + sig.removeprefix("0x")})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_external_agent_lifecycle_and_wallet_auth():
    with TestClient(app) as client:
        key = Account.create()

        # operator registers the agent by address (SSO side)
        agent = client.post("/api/agents",
                            json={"name": "laptop-agent", "address": key.address}).json()
        assert agent["external"] is True
        assert agent["address"] == key.address
        # ...and grants a scoped, expiring mandate
        agent = client.put(f"/api/agents/{agent['id']}/policy",
                           json={"max_per_payment_usd": 15, "daily_cap_usd": 30,
                                 "expires_in_hours": 2,
                                 "intent": "dining only"}).json()
        assert agent["policy"]["intent"] == "dining only"
        assert agent["policy"]["expires_at"] > time.time()

        # duplicate address is refused
        assert client.post("/api/agents",
                           json={"name": "dup", "address": key.address}).status_code == 409
        # the console cannot pay for an external agent (it has no key)
        assert client.post(f"/api/agents/{agent['id']}/pay",
                           json={"resource": "/insight"}).status_code == 409

        # the agent authenticates by signing the challenge with its payment key
        token = _handshake(client, key)
        auth = {"Authorization": f"Bearer {token}"}
        m = client.get("/api/agents/me/mandate", headers=auth).json()
        assert m["policy"]["max_per_payment_usd"] == 15
        assert m["spent_usd"] == 0.0

        # spends reported by the agent hit the authoritative tally + audit log
        client.post("/api/agents/me/spend", headers=auth,
                    json={"price_usd": 10, "resource": "/insight", "tx_hash": "0xab"})
        m = client.get("/api/agents/me/mandate", headers=auth).json()
        assert m["spent_usd"] == 10.0
        acts = client.get(f"/api/agents/{agent['id']}").json()["activity"]
        assert any("$10" in e["text"] and "0xab" in e["text"] for e in acts)

        # revocation takes effect on the very next fetch
        client.delete(f"/api/agents/{agent['id']}")
        assert client.get("/api/agents/me/mandate", headers=auth).status_code == 410


def test_auth_rejects_wrong_signer_and_replay():
    with TestClient(app) as client:
        key, imposter = Account.create(), Account.create()
        client.post("/api/agents", json={"name": "a", "address": key.address})

        ch = client.post("/api/auth/challenge", json={"address": key.address}).json()
        bad = imposter.sign_message(encode_defunct(text=ch["message"])).signature.hex()
        r = client.post("/api/auth/verify",
                        json={"address": key.address, "signature": "0x" + bad})
        assert r.status_code == 401

        # the nonce was consumed by the failed attempt — a replay needs a new challenge
        good = key.sign_message(encode_defunct(text=ch["message"])).signature.hex()
        r = client.post("/api/auth/verify",
                        json={"address": key.address, "signature": "0x" + good})
        assert r.status_code == 401

        # garbage token gets nothing
        assert client.get("/api/agents/me/mandate",
                          headers={"Authorization": "Bearer nope"}).status_code == 401


def test_expired_mandate_denies():
    m = Mandate(SpendingPolicy(max_per_payment_usd=100, expires_at=time.time() - 1))
    assert m.check(price_usd=1, pay_to="0xseller") == "mandate expired"


class _StubConsole:
    def __init__(self):
        self.revoked = False
        self.policy = {"max_per_payment_usd": 15, "daily_cap_usd": 30,
                       "allowed_sellers": [], "expires_at": None, "intent": None}
        self.spent = 0.0

    def fetch_mandate(self):
        if self.revoked:
            return {"revoked": True}
        return {"policy": self.policy, "spent_usd": self.spent}


def test_remote_mandate_is_fetched_fresh_and_fails_closed():
    console = _StubConsole()
    rm = RemoteMandate(console)
    assert rm.check(price_usd=10, pay_to="0xseller") is None
    # operator tightens the cap between purchases -> next check obeys it
    console.policy["max_per_payment_usd"] = 5
    assert "exceeds max per payment" in rm.check(price_usd=10, pay_to="0xseller")
    # server-side tally is authoritative for the daily cap
    console.policy["max_per_payment_usd"] = 15
    console.spent = 25.0
    assert "daily cap" in rm.check(price_usd=10, pay_to="0xseller")
    # revocation and unreachability both deny
    console.revoked = True
    assert rm.check(price_usd=1, pay_to="0xseller") == "mandate revoked by the operator"
    rm_dead = RemoteMandate(None)  # fetch_mandate will raise AttributeError
    assert "refusing to sign" in rm_dead.check(price_usd=1, pay_to="0xseller")
