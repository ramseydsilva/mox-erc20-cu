# ai-wallet — autonomous agent payments over x402

A runnable demonstration of an **AI agent paying for services autonomously** over
the [x402](https://x402.org) protocol, settling in **USDC**. An agent discovers
services from a marketplace, decides what to buy within a spending **mandate**,
and pays with a signed authorization — no human in the loop, and the agent never
needs gas.

This runs on the **official `x402` SDK** and a real facilitator: settlement is
genuine x402/EIP-3009, on **Base Sepolia** in live mode (via the free
`x402.org` facilitator) or fully **offline** with a fake facilitator for demos
and tests.

> **History.** This began as the Cyfrin Updraft Vyper ERC-20 exercise
> (`snek_token.vy` + Moccasin), then became a from-scratch x402 demo, and was
> then **migrated onto the official x402 SDK** — deleting our hand-rolled payment
> primitives. See [`docs/x402-migration.md`](docs/x402-migration.md) for that
> story. Docs named `x402-demo.md`, `web-ui.md`, `web-console.md` describe the
> pre-migration design and are kept only for history.

## The parties

- **Buyer** (`apps/buyer`) — holds a wallet; discovers services from the gateway,
  and pays the seller **directly** via the official x402 client. A USD
  **mandate** (max-per-payment, daily cap, seller allowlist) is checked *before*
  it signs. The autonomous variant lets Claude drive discover → price → buy.
- **Seller** (`apps/seller`) — a real x402 resource server; prices each request
  (flat or dynamic) and delegates verify+settle to a facilitator. Holds no gas.
- **Facilitator gateway** (`apps/facilitator`) — **us**: a marketplace `/directory`
  across sellers and a live **observer** dashboard. Deliberately *not* in the
  payment path (the x402 client won't let a middleman intercept a payment), and
  never touches funds.
- **Real facilitator** — `x402.org` (testnet, free) or Coinbase's CDP facilitator
  (mainnet). Verifies the signature and settles the USDC transfer, paying gas.

## Quickstart — the demo

```bash
uv sync

# offline (default): fake facilitator, no chain, no network, no funded wallet
uv run python -m apps.demo

# chain: REAL on-chain settlement on a chain you control (local anvil, Tenderly)
anvil &  uv run python -m script.setup_chain   # deploys the EIP-3009 token
MODE=chain TOKEN_ADDRESS=0x<printed-above> uv run python -m apps.demo

# live: settle real testnet USDC on Base Sepolia via x402.org
MODE=live BUYER_KEY=0x<key-holding-base-sepolia-USDC> uv run python -m apps.demo
```

The three modes and how to move between them (anvil → Tenderly → Base Sepolia)
are documented in [`docs/dev-chains.md`](docs/dev-chains.md).

It starts the seller + gateway, runs one purchase (a scripted booking, or an
autonomous Claude run with `ANTHROPIC_API_KEY`/`GOAL` set), and leaves the
services up so you can open the **observer** at the gateway URL it prints. Full
guide: [`docs/topology-demo.md`](docs/topology-demo.md).

## The web console

An operator UI to **register an AI agent and govern its spending**: create its
wallet, grant a USD **mandate**, then watch it buy — every payment gated by the
mandate before the agent signs.

```bash
uv run python -m web.app     # offline by default; then open http://127.0.0.1:8000
```

## The buyer MCP server

Give Claude Code (or any MCP client) a wallet and a mandate: `apps/mcp_buyer.py`
exposes `wallet` / `discover` / `quote` / `buy` tools, checks the mandate before
signing, self-funds from the faucet, and links every settlement to the explorer.
This repo's `.mcp.json` wires it up automatically for Claude Code sessions in
this directory; elsewhere:

```bash
claude mcp add ai-wallet-buyer -- uv --directory /path/to/ai-wallet run python -m apps.mcp_buyer
```

Defaults target the deployed demo stack; mandate knobs:
`MANDATE_MAX_PER_PAYMENT_USD`, `MANDATE_DAILY_CAP_USD`, `MANDATE_ALLOWED_SELLERS`.

## Tests

Everything runs offline (no network, no API key, no funded wallet):

```bash
uv run pytest -q
```

- `tests/test_topology.py` — the full stack (directory, flat + dynamic purchase,
  mandate denial, autonomous booking, observer feed).
- `tests/test_seller_x402.py`, `test_buyer_x402.py` — the seller and buyer.
- `tests/test_x402_sdk.py` — the raw SDK handshake against the fake facilitator.
- `tests/test_web.py` — the console backend.
- `tests/test_token.py` — the SNEK Vyper token (the repo's original ERC-20).

## Project layout

```
apps/
  buyer/       X402BuyerClient (SDK) + USD mandate + the autonomous Claude loop
  seller/      build_x402_seller_app: real x402 resource server (PaymentMiddlewareASGI)
  facilitator/ build_gateway_app: directory + observer (not in the funds path)
  testing/     FakeFacilitatorClient (offline, no-chain settlement stub)
  demo.py      one-command launcher (offline + live)
market/
  catalog.py       payment-agnostic Service + insight_service (USD)
  reservations.py  The Gilded Fork — USD demand pricing + fulfilment
web/
  app.py, agents.py, static/   the Agent Payments Console
contracts/, script/deploy.py   the original SNEK Vyper ERC-20 (independent layer)
docs/
  topology-demo.md   how to run the demo + the architecture
  x402-migration.md  the migration to the official SDK (what/why/how)
```

## How this maps to production

| Aspect | This demo | Production |
|---|---|---|
| SDK | official `x402` | same |
| Settlement asset | USDC (testnet) | USDC (mainnet) |
| Chain | Base Sepolia (or offline fake) | Base mainnet, etc. |
| Facilitator | `x402.org` (free testnet) | Coinbase CDP (needs API keys) |
| Buyer needs gas | no | no |
| Custody | `eth_account` local key | managed (KMS/HSM) |

Mainnet is a config swap (CDP facilitator + `eip155:8453`); managed custody is the
main remaining piece for real agents.

## Formatting

```bash
uv run ruff check . --fix
uv run ruff check --select I --fix
uv run mamushi contracts/
```
