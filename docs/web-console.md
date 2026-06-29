# Agent Payments Console (web interface)

> This is the backend/API and deployment **reference**. For the product concept,
> the screen-by-screen UI walkthrough, the token/protocol layer, and the design
> rationale, read the flagship guide: [`web-ui.md`](web-ui.md).

A browser UI for the x402 demo, built from the perspective of a human operator
who wants to **register an AI agent and authorize it to make payments**. It
turns the command-line demo into an interactive product:

1. **Register an agent** — name it; the backend generates its wallet (keypair)
   and shows the address. This is the agent's identity.
2. **Fund it** — top it up with SNEK from the faucet. The UI shows **0 ETH**
   with a "gasless" badge — the agent never needs the native gas token.
3. **Grant a spending mandate** — set a **max per payment**, a **daily cap**, an
   optional **seller allowlist**, and the **authorization validity window**.
   This is the operator authorizing the agent to spend *within limits*
   (conceptually like Google AP2's mandates).
4. **Marketplace** — the seller's `/insight` service with its price and a "Have
   agent buy" button.
5. **Live activity feed** — watch the x402 handshake play out: `GET → 402 →
   policy check → sign → settle`, colour-coded by actor (buyer / seller /
   policy / system), with the tx hash and balances updating.
6. **Safety demos** — "Attempt replay" re-sends the last signed authorization
   (rejected on-chain); setting the per-payment cap below the price makes the
   mandate refuse to sign.

The mandate is **enforced before the agent signs anything** — an over-limit or
off-allowlist request is denied and never becomes a signature. That enforcement
is the substantive part of "registering an agent to perform payments".

## Architecture

```
browser (vanilla JS SPA)
        │  fetch /api/*
        ▼
FastAPI backend  (web/app.py)
  ├─ AgentRegistry + SpendingPolicy   (web/agents.py)  ← registration + mandate
  ├─ BuyerAgent (signs, with a policy guard)           ← reuses x402/
  ├─ Facilitator + Web3ChainClient    (submits, pays gas)
  └─ SellerServer (in-process)        ← the x402 seller
        │
        ▼
   anvil (local chain) + SNEK token (EIP-3009)
```

The backend is a thin layer over the existing `x402/` package — no chain logic
is duplicated. The only new pieces are the registry/mandate (`web/agents.py`)
and the HTTP surface (`web/app.py`).

## Running

```bash
uv sync
uv run mox compile                 # builds out/snek_token.json (git-ignored)
uv run python -m web.app           # one command: starts anvil, deploys SNEK,
                                   # runs the seller, serves the console
# open http://127.0.0.1:8000
```

One-command bring-up auto-starts anvil if it isn't already running, deploys the
SNEK token, and runs the seller service in-process. If you'd rather manage anvil
yourself, just start `anvil` first — the app detects and reuses it.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | network, token, seller service + price |
| POST | `/api/agents` | register an agent (creates its wallet) |
| GET | `/api/agents` / `/api/agents/{id}` | list / detail (live balances, policy, activity) |
| POST | `/api/agents/{id}/fund` | faucet SNEK to the agent |
| PUT | `/api/agents/{id}/policy` | set the spending mandate |
| POST | `/api/agents/{id}/pay` | agent buys a resource (policy enforced, then x402) |
| POST | `/api/agents/{id}/replay` | re-send the last authorization (demonstrates rejection) |

## Tests

`tests/test_web.py` drives the route handlers against an in-memory chain and a
real localhost seller — covering registration, funding, settlement,
mandate denial (per-payment cap and seller allowlist), the daily cap, and the
replay rejection — with no anvil node required:

```bash
uv run pytest tests/test_web.py -q
```
