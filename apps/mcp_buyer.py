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
"""

from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass

import requests
from eth_account import Account

from apps.buyer import Mandate, PaymentDeclined, SpendingPolicy, X402BuyerClient
from apps.chain import ANVIL_KEY_0, ChainSettings, register_chain_network, token_balance_usd
from apps.demo import _poster

DEPLOYED = "ramseydsilva.com"
KEYFILE = pathlib.Path.home() / ".ai-wallet" / "buyer.key"


@dataclass
class BuyerSession:
    buyer: X402BuyerClient
    mandate: Mandate
    settings: ChainSettings
    explorer_url: str
    faucet_url: str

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

    allowed = [a.strip().lower()
               for a in os.environ.get("MANDATE_ALLOWED_SELLERS", "").split(",") if a.strip()]
    mandate = Mandate(SpendingPolicy(
        max_per_payment_usd=float(os.environ.get("MANDATE_MAX_PER_PAYMENT_USD", "20")),
        daily_cap_usd=float(os.environ.get("MANDATE_DAILY_CAP_USD", "50")),
        allowed_sellers=allowed,
    ))

    directory = os.environ.get("DIRECTORY_URL", f"https://observer.{DEPLOYED}/directory")
    gateway = directory.rsplit("/", 1)[0]  # …/directory -> gateway base
    buyer = X402BuyerClient(_load_account(), directory,
                            log=_poster(gateway, lambda *a: None),
                            mandate=mandate, network=settings.network)
    return BuyerSession(
        buyer=buyer, mandate=mandate, settings=settings,
        explorer_url=os.environ.get("EXPLORER_URL", f"https://explorer.{DEPLOYED}").rstrip("/"),
        faucet_url=os.environ.get("FAUCET_URL", f"https://faucet.{DEPLOYED}").rstrip("/"),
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
    p = s.mandate.policy
    try:
        balance = token_balance_usd(s.settings, s.address)
    except Exception:  # noqa: BLE001 - RPC down shouldn't kill the tool
        balance = None
    return {
        "address": s.address,
        "network": s.settings.network,
        "balance_usd": balance,
        "mandate": {
            "max_per_payment_usd": p.max_per_payment_usd,
            "daily_cap_usd": p.daily_cap_usd,
            "spent_this_session_usd": s.mandate.spent_usd,
            "allowed_sellers": p.allowed_sellers or "any",
        },
    }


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
