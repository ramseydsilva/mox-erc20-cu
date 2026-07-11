"""Buyer MCP server (issue #26): give any MCP client — Claude Code, Claude
Desktop — a wallet and a mandate, so the model can discover, quote, and buy
from the x402 marketplace *under governed autonomy*.

The keys and the mandate live HERE, on the user's machine, and every payment
is checked at the signing boundary before the buyer signs — the model only
ever sees tools. Register with Claude Code:

    claude mcp add ai-wallet-buyer -- \
        uv --directory /path/to/ai-wallet run python -m apps.mcp_buyer

Defaults point at the deployed demo stack (observer/rpc/faucet/explorer
.ramseydsilva.com) and self-fund from the faucet on first run. Environment:

- ``DIRECTORY_URL``     marketplace directory   (default: deployed observer)
- ``NETWORK`` / ``TOKEN_ADDRESS`` / ``TOKEN_NAME`` / ``TOKEN_VERSION`` /
  ``TOKEN_DECIMALS`` / ``RPC_URL``   chain + settlement asset (defaults:
  the deployed demo chain and its SNEK token)
- ``BUYER_KEY``         wallet private key; else one is created and persisted
                        at ``~/.ai-wallet/buyer.key``
- ``FAUCET_URL``        self-funding faucet ("" disables)
- ``EXPLORER_URL``      block explorer for receipt links
- ``MANDATE_MAX_PER_PAYMENT_USD`` (default 20) · ``MANDATE_DAILY_CAP_USD``
  (default 50) · ``MANDATE_ALLOWED_SELLERS`` (comma-separated addresses;
  empty = any) — the spending mandate. The daily-cap tally is per-process.
- ``CONSOLE_URL``       optional control plane. When set, the mandate above is
  ignored: the agent authenticates to the ai-wallet console by signing a
  challenge with its payment key, fetches its operator-granted mandate fresh
  before every purchase (so tightening/revoking applies immediately), and
  reports each spend back. Unset = self-governed exactly as before.
"""

from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass
from urllib.parse import urlparse

import requests
from eth_account import Account
from eth_account.messages import encode_defunct

from apps.buyer import Mandate, PaymentDeclined, SpendingPolicy, X402BuyerClient
from apps.chain import ANVIL_KEY_0, ChainSettings, register_chain_network, token_balance_usd
from apps.demo import _poster

DEPLOYED = "ramseydsilva.com"
KEYFILE = pathlib.Path.home() / ".ai-wallet" / "buyer.key"


class ConsoleClient:
    """Control-plane client: authenticates to the ai-wallet console by signing
    a challenge with the *payment* key (the wallet is the identity), then
    fetches the mandate and reports spends under the issued session token."""

    def __init__(self, base_url: str, account):
        self._base = base_url.rstrip("/")
        self._account = account
        self._token: str | None = None

    def _auth(self) -> None:
        r = requests.post(f"{self._base}/api/auth/challenge",
                          json={"address": self._account.address}, timeout=15)
        r.raise_for_status()
        message = r.json()["message"]
        sig = self._account.sign_message(encode_defunct(text=message)).signature.hex()
        r = requests.post(f"{self._base}/api/auth/verify",
                          json={"address": self._account.address,
                                "signature": "0x" + sig.removeprefix("0x")}, timeout=15)
        r.raise_for_status()
        self._token = r.json()["token"]

    def _request(self, method: str, path: str, **kw) -> requests.Response:
        for attempt in (1, 2):
            if self._token is None:
                self._auth()
            r = requests.request(method, self._base + path, timeout=15,
                                 headers={"Authorization": f"Bearer {self._token}"}, **kw)
            if r.status_code == 401 and attempt == 1:
                self._token = None  # token lost (console restart) — re-auth once
                continue
            return r
        return r  # pragma: no cover

    def fetch_mandate(self) -> dict:
        r = self._request("GET", "/api/agents/me/mandate")
        if r.status_code == 410:
            return {"revoked": True}
        r.raise_for_status()
        return r.json()

    def report_spend(self, price_usd: float, resource: str, tx_hash: str) -> None:
        try:  # best-effort: a lost report shows up as console/agent tally drift
            self._request("POST", "/api/agents/me/spend",
                          json={"price_usd": price_usd, "resource": resource,
                                "tx_hash": tx_hash or ""})
        except Exception:  # noqa: BLE001
            pass


class RemoteMandate:
    """Mandate facade over the console: policy and the authoritative spend
    tally are fetched fresh on every check, so operator changes (tighten,
    expire, revoke) take effect on the very next purchase. Fail-closed: if
    the console can't be reached, nothing gets signed."""

    def __init__(self, console: ConsoleClient):
        self._console = console
        self.policy: SpendingPolicy | None = None  # last seen, for display
        self.spent_usd = 0.0

    def check(self, *, price_usd: float, pay_to: str) -> str | None:
        try:
            data = self._console.fetch_mandate()
        except Exception as exc:  # noqa: BLE001
            return f"console unreachable ({type(exc).__name__}) — refusing to sign"
        if data.get("revoked"):
            return "mandate revoked by the operator"
        p = data["policy"]
        self.policy = SpendingPolicy(
            max_per_payment_usd=p.get("max_per_payment_usd"),
            daily_cap_usd=p.get("daily_cap_usd"),
            allowed_sellers=p.get("allowed_sellers") or [],
            expires_at=p.get("expires_at"),
            intent=p.get("intent"),
        )
        self.spent_usd = data.get("spent_usd", 0.0)
        return Mandate(self.policy, spent_usd=self.spent_usd).check(
            price_usd=price_usd, pay_to=pay_to)

    def record(self, price_usd: float) -> None:
        # The console's tally is authoritative; do_buy reports the settlement
        # with full details right after this.
        self.spent_usd += price_usd


@dataclass
class BuyerSession:
    buyer: X402BuyerClient
    mandate: Mandate | RemoteMandate
    settings: ChainSettings
    explorer_url: str
    faucet_url: str
    console: ConsoleClient | None = None

    @property
    def address(self) -> str:
        return self.buyer._account.address  # noqa: SLF001 - same package


def _load_account() -> Account:
    key = os.environ.get("BUYER_KEY")
    if key:
        return Account.from_key(key)
    if KEYFILE.exists():
        return Account.from_key(KEYFILE.read_text().strip())
    account = Account.create()
    KEYFILE.parent.mkdir(parents=True, exist_ok=True)
    KEYFILE.write_text(account.key.hex())
    KEYFILE.chmod(0o600)
    return account


def build_session() -> BuyerSession:
    settings = ChainSettings(
        network=os.environ.get("NETWORK", "eip155:31337"),
        rpc_url=os.environ.get("RPC_URL", f"https://rpc.{DEPLOYED}"),
        token_address=os.environ.get(
            "TOKEN_ADDRESS", "0x5FbDB2315678afecb367f032d93F642f64180aa3"),
        token_name=os.environ.get("TOKEN_NAME", "snek_token"),
        token_version=os.environ.get("TOKEN_VERSION", "1"),
        token_decimals=int(os.environ.get("TOKEN_DECIMALS", "18")),
        facilitator_key=ANVIL_KEY_0,  # unused by the buyer; settlement is the seller's side
    )
    register_chain_network(settings)

    account = _load_account()

    # Governance source: CONSOLE_URL set -> the console is the control plane
    # (mandate fetched fresh per purchase, spends reported back, identity
    # proven by signing with the payment key). Unset -> self-governed from
    # local env, exactly the v1 behavior.
    console_url = os.environ.get("CONSOLE_URL", "").rstrip("/")
    console = ConsoleClient(console_url, account) if console_url else None
    if console is not None:
        mandate: Mandate | RemoteMandate = RemoteMandate(console)
    else:
        allowed = [a.strip().lower()
                   for a in os.environ.get("MANDATE_ALLOWED_SELLERS", "").split(",") if a.strip()]
        mandate = Mandate(SpendingPolicy(
            max_per_payment_usd=float(os.environ.get("MANDATE_MAX_PER_PAYMENT_USD", "20")),
            daily_cap_usd=float(os.environ.get("MANDATE_DAILY_CAP_USD", "50")),
            allowed_sellers=allowed,
        ))

    directory = os.environ.get("DIRECTORY_URL", f"https://observer.{DEPLOYED}/directory")
    gateway = directory.rsplit("/", 1)[0]  # …/directory -> gateway base
    buyer = X402BuyerClient(account, directory,
                            log=_poster(gateway, lambda *a: None),
                            mandate=mandate, network=settings.network)
    return BuyerSession(
        buyer=buyer, mandate=mandate, settings=settings,
        explorer_url=os.environ.get("EXPLORER_URL", f"https://explorer.{DEPLOYED}").rstrip("/"),
        faucet_url=os.environ.get("FAUCET_URL", f"https://faucet.{DEPLOYED}").rstrip("/"),
        console=console,
    )


def ensure_funded(s: BuyerSession, threshold_usd: float = 10.0) -> str | None:
    """Self-fund from the faucet when the balance runs low. Best-effort —
    a cooldown (429) or an unreachable faucet just leaves the balance as is."""
    if not s.faucet_url:
        return None
    try:
        if token_balance_usd(s.settings, s.address) >= threshold_usd:
            return None
        r = requests.post(f"{s.faucet_url}/api/drip",
                          json={"address": s.address}, timeout=30)
        if r.ok:
            return f"faucet dripped ${r.json()['dripped_usd']:g}"
        return f"faucet declined: {r.json().get('detail', r.status_code)}"
    except Exception as exc:  # noqa: BLE001 - funding is best-effort
        return f"faucet unreachable: {exc}"


# ---------------------------------------------------------------------------
# Tool implementations (plain functions over a session — unit-testable).
# ---------------------------------------------------------------------------
def wallet_info(s: BuyerSession) -> dict:
    try:
        balance = token_balance_usd(s.settings, s.address)
    except Exception:  # noqa: BLE001 - RPC down shouldn't kill the tool
        balance = None
    info: dict = {"address": s.address, "network": s.settings.network,
                  "balance_usd": balance}
    spent = s.mandate.spent_usd
    if s.console is not None:
        try:
            data = s.console.fetch_mandate()
        except Exception as exc:  # noqa: BLE001
            info["mandate"] = {"source": "console", "error": f"unreachable: {exc}"}
            return info
        if data.get("revoked"):
            info["mandate"] = {"source": "console", "revoked": True}
            return info
        p = data["policy"]
        spent = data.get("spent_usd", 0.0)
        mandate = {"source": "console (operator-governed)",
                   "max_per_payment_usd": p.get("max_per_payment_usd"),
                   "daily_cap_usd": p.get("daily_cap_usd"),
                   "allowed_sellers": p.get("allowed_sellers") or "any",
                   "expires_at": p.get("expires_at"),
                   "intent": p.get("intent")}
    else:
        p = s.mandate.policy
        mandate = {"source": "local (self-governed)",
                   "max_per_payment_usd": p.max_per_payment_usd,
                   "daily_cap_usd": p.daily_cap_usd,
                   "allowed_sellers": p.allowed_sellers or "any"}
    mandate["spent_usd"] = spent
    info["mandate"] = mandate
    return info


def do_buy(s: BuyerSession, buy_url: str, params: dict | None) -> dict:
    try:
        outcome = s.buyer.buy(buy_url, params or {})
    except PaymentDeclined as exc:
        reason = str(exc)
        status = "denied_by_mandate" if reason.startswith("policy:") else "failed"
        return {"status": status, "reason": reason,
                "note": "The mandate blocked this before anything was signed. "
                        "Relay the reason to the user; do not retry unchanged."}
    result = {"status": "settled", "paid_usd": outcome.paid_usd,
              "tx_hash": outcome.tx_hash, "resource": outcome.resource}
    if outcome.tx_hash and s.explorer_url:
        result["explorer_tx"] = f"{s.explorer_url}/tx/{outcome.tx_hash}"
    if s.console is not None:
        s.console.report_spend(outcome.paid_usd, urlparse(buy_url).path,
                               outcome.tx_hash or "")
    return result


# ---------------------------------------------------------------------------
# MCP wiring
# ---------------------------------------------------------------------------
def main() -> None:
    from mcp.server.fastmcp import FastMCP

    session = build_session()
    funded = ensure_funded(session)

    mcp = FastMCP(
        "ai-wallet-buyer",
        instructions=(
            "You hold a funded crypto wallet (USD-denominated) governed by a "
            "spending mandate your owner granted. Buy marketplace services "
            "over x402 when it serves the user's request: discover -> quote "
            "(for parameterized services) -> buy. Denials come from the "
            "mandate — report them; never try to work around them."
            + (f" Startup: {funded}." if funded else "")
        ),
    )

    @mcp.tool()
    def wallet() -> dict:
        """Your wallet: address, balance (USD), and the spending mandate
        (per-payment cap, session cap, seller allowlist, spent so far)."""
        ensure_funded(session)
        return wallet_info(session)

    @mcp.tool()
    def discover() -> list[dict]:
        """List services for sale on the marketplace. Each has a `buy_url`,
        seller, `kind` ("flat" or "parameterized"), and price info."""
        return session.buyer.discover()

    @mcp.tool()
    def quote(buy_url: str, params: dict | None = None) -> dict:
        """Exact USD price for a service, without buying. For parameterized
        services pass `params` (restaurant: date YYYY-MM-DD, time HH:MM,
        party N)."""
        return session.buyer.quote(buy_url, params)

    @mcp.tool()
    def buy(buy_url: str, params: dict | None = None) -> dict:
        """Buy a service: the mandate is checked, then your wallet signs an
        EIP-3009 authorization and the seller settles it on-chain. Returns
        the resource plus a settlement tx link — or a mandate denial."""
        return do_buy(session, buy_url, params)

    mcp.run()  # stdio


if __name__ == "__main__":
    main()
