# x402 Agent-to-Agent Payment Demo

A runnable demonstration of **two AI agents transacting over the
[x402](https://www.coinbase.com/developer-platform/discover/launches/x402)
protocol** — a buyer agent pays a seller agent for a resource, autonomously,
settling in an ERC-20 token on-chain with no human in the loop.

Settlement uses **EIP-3009 signed authorizations**, the same mechanism real x402
uses with USDC: the **buyer holds zero ETH and never sends a transaction** — it
*signs* an authorization off-chain, and the **seller submits it and pays the
gas**. Everything else is real too: real HTTP `402 Payment Required`, real
`X-PAYMENT` / `X-PAYMENT-RESPONSE` headers. The only differences from "real life"
are the settlement asset (this repo's `SNEK` token instead of USDC) and the
chain (local [anvil](https://book.getfoundry.sh/anvil/) instead of Base/Solana).

> **Origin.** This started life as the Cyfrin Updraft Vyper course's ERC-20
> exercise (`snek_token.vy` + Moccasin tooling). It has been repurposed: the
> token is now the settlement asset for the x402 demo, and the course's
> fuzz-exercise scaffolding and planted bug have been removed.

- [What it does](#what-it-does)
- [The flow](#the-flow)
- [Web console](#web-console)
- [Prerequisites](#prerequisites)
- [Quickstart](#quickstart)
- [Tests](#tests)
- [Project layout](#project-layout)
- [How this maps to real x402](#how-this-maps-to-real-x402)
- [Formatting](#formatting)

## What it does

| Agent | Role | Wallet |
|---|---|---|
| **Buyer agent** | Wants the resource; **signs** to pay (0 ETH) | a fresh random key |
| **Seller agent** | Sells `/insight`; **submits** the authorization, pays gas | anvil account[1] |
| Deployer | Mints `SNEK`, funds the buyer with SNEK only | anvil account[0] |

Running the demo prints a colour-coded transcript of the two agents
negotiating, the settlement transaction hash, and balances moving from
`buyer 100 / seller 0` to `buyer 90 / seller 10` SNEK — with the **buyer's ETH
untouched throughout** — followed by a re-sent authorization rejected on-chain
as a replay.

## The flow

```
buyer ──GET /insight───────────────▶ seller
      ◀── 402 Payment Required ──────        (body: x402 "accepts" + EIP-712 domain)
   [buyer SIGNS an EIP-3009 authorization off-chain — no tx, no gas]
buyer ──GET /insight + X-PAYMENT────▶ seller     (header: the signed authorization)
                          [seller submits transferWithAuthorization, pays gas;
                           the token contract verifies sig + nonce + time window]
      ◀── 200 OK + X-PAYMENT-RESPONSE         (body: the resource + a receipt)
```

1. **Quote** — Buyer requests the resource; seller replies `402` with the x402
   `accepts` requirements, including the EIP-712 domain to sign over.
2. **Sign** — Buyer signs an EIP-3009 `TransferWithAuthorization` (amount, payee,
   validity window, random nonce) with its key. No chain interaction, no gas.
3. **Prove** — Buyer retries with the signed authorization in the `X-PAYMENT`
   header.
4. **Submit & settle** — The seller submits `transferWithAuthorization` on-chain
   (paying gas); the **token contract** verifies the signature, rejects reused
   nonces, and enforces the time window, then the resource is returned.

Full write-up and code walkthrough: [`docs/x402-demo.md`](docs/x402-demo.md).

## Web console

There's also a browser UI built from the perspective of an operator who wants to
**register an AI agent and authorize it to pay** — create the agent's wallet,
fund it with SNEK (0 ETH — gasless), grant it a **spending mandate** (per-payment
max, daily cap, seller allowlist), then watch it transact with the mandate
enforced *before every signature*.

```bash
uv run mox compile           # build the token artifact if needed
uv run python -m web.app     # starts anvil + deploys SNEK + serves the console
# open http://127.0.0.1:8000
```

Full product & interface guide: [`docs/web-ui.md`](docs/web-ui.md) · backend/API
& deployment reference: [`docs/web-console.md`](docs/web-console.md) · docs index:
[`docs/README.md`](docs/README.md).

## Prerequisites

- [uv](https://github.com/astral-sh/uv) — Python environment & dependencies.
- [anvil](https://book.getfoundry.sh/anvil/) — local Ethereum chain
  (`anvil --version` should print a version).
- [moccasin](https://github.com/Cyfrin/moccasin) — used to compile the Vyper
  token (`mox --version`). Installed into the project venv by `uv sync`.

## Quickstart

```bash
# 1. install dependencies
uv sync

# 2. compile the SNEK token (the demo reads out/snek_token.json at runtime)
uv run mox compile

# 3. start a local chain (leave running in its own terminal)
anvil

# 4. run the demo
uv run python script/run_x402_demo.py
```

> `out/` is git-ignored, so step 2 is required on a fresh clone before the demo
> can deploy the token.

## Tests

The x402 logic is tested against an in-memory fake chain, so **these need no
anvil node**:

```bash
uv run pytest tests/test_x402.py -q
```

The full suite (x402 + the SNEK token tests) is fast and green:

```bash
uv run pytest -q
```

## Project layout

```
contracts/
  snek_token.vy        SNEK ERC-20 + EIP-3009 (transferWithAuthorization, …)
x402/
  types.py             PaymentRequirements / PaymentPayload / SettlementReceipt
                       + the base64-JSON X-PAYMENT header codec
  eip3009.py           EIP-712 signing of the authorization (buyer side)
  chain.py             ChainClient protocol; Web3ChainClient (anvil) +
                       FakeChainClient (tests)
  facilitator.py       submits the authorization; surfaces on-chain rejections
  seller_agent.py      http.server service exposing the 402-gated /insight
  buyer_agent.py       the autonomous 402 → sign → retry client loop (no chain)
web/
  app.py               FastAPI backend + one-command bring-up; serves the console
  agents.py            agent registry + spending mandate (the registration layer)
  static/              the single-page console (index.html, app.js, styles.css)
script/
  deploy.py            Moccasin deploy script for the token
  run_x402_demo.py     orchestrates deploy + fund + serve + buy; prints transcript
tests/
  test_token.py        SNEK token behaviour
  test_eip3009.py      contract-level EIP-3009: sig, replay, expiry, payee (boa)
  test_x402.py         agent layer: header codec + facilitator (no chain needed)
  test_web.py          console backend: registration, mandate, settle, replay
docs/
  README.md            docs index + "what we built and why" + rationale
  web-ui.md            flagship product & interface guide (+ token/protocol)
  x402-demo.md         detailed walkthrough + mapping to production x402
  web-console.md       backend architecture, REST API, k8s deployment
```

## How this maps to real x402

| Aspect | This demo | Production x402 |
|---|---|---|
| Settlement asset | `SNEK` (this repo's token) | USDC (typically) |
| Chain | local anvil (chain id 31337) | Base, Solana, etc. |
| Transport | real HTTP `402` + `X-PAYMENT` headers | same |
| Payment proof | **signed EIP-3009 authorization** | same (`exact` scheme) |
| Buyer needs gas | **no** | no |
| Round-trips | **one** | one |
| Replay protection | **on-chain nonce** in the token | same |
| Facilitator | in-process; submits + pays gas | often a separate hosted service |

The remaining differences are environmental (token + chain) and architectural
(production usually runs the facilitator as a separate service the resource
server calls). The payment mechanism itself — a signed EIP-3009 authorization a
third party submits — matches production x402. See
[`docs/x402-demo.md`](docs/x402-demo.md) for details.

## Formatting

```bash
uv run ruff check . --fix
uv run ruff check --select I --fix
uv run mamushi contracts/
```
