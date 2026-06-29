# x402 Agent-to-Agent Payment Demo

A runnable demonstration of **two AI agents transacting over the
[x402](https://www.coinbase.com/developer-platform/discover/launches/x402)
protocol** — a buyer agent pays a seller agent for a resource, autonomously,
settling in an ERC-20 token on-chain with no human in the loop.

It's a faithful local stand-in for production x402: real HTTP `402 Payment
Required` responses, real `X-PAYMENT` / `X-PAYMENT-RESPONSE` headers, and a real
on-chain token transfer doing the settlement. The only differences from "real
life" are the settlement asset (this repo's `SNEK` token instead of USDC) and
the chain (local [anvil](https://book.getfoundry.sh/anvil/) instead of
Base/Solana).

> **Origin.** This started life as the Cyfrin Updraft Vyper course's ERC-20
> exercise (`snek_token.vy` + Moccasin tooling). It has been repurposed: the
> token is now the settlement asset for the x402 demo, and the course's
> fuzz-exercise scaffolding and planted bug have been removed.

- [What it does](#what-it-does)
- [The flow](#the-flow)
- [Prerequisites](#prerequisites)
- [Quickstart](#quickstart)
- [Tests](#tests)
- [Project layout](#project-layout)
- [How this maps to real x402](#how-this-maps-to-real-x402)
- [Formatting](#formatting)

## What it does

| Agent | Role | Wallet (anvil dev account) |
|---|---|---|
| **Buyer agent** | Wants a paid resource; pays autonomously | account[2] |
| **Seller agent** | Sells `/insight` behind an x402 paywall | account[1] |
| Deployer | Mints the `SNEK` supply, funds the buyer | account[0] |

Running the demo prints a colour-coded transcript of the two agents
negotiating, the settlement transaction hash, and balances moving from
`buyer 100 / seller 0` to `buyer 90 / seller 10` SNEK — followed by a rejected
replay attempt proving the same payment can't be spent twice.

## The flow

```
buyer ──GET /insight───────────────▶ seller
      ◀── 402 Payment Required ──────        (body: x402 "accepts" requirements)
   [buyer pays: SNEK.transfer(seller, 10) on anvil]  →  tx 0x…
buyer ──GET /insight + X-PAYMENT────▶ seller
                                      [facilitator verifies the transfer on-chain]
      ◀── 200 OK + X-PAYMENT-RESPONSE         (body: the resource + a receipt)
```

1. **Quote** — Buyer requests the resource; seller replies `402` with the x402
   `accepts` requirements (token, recipient, price).
2. **Pay** — Buyer makes a real on-chain `SNEK.transfer` to the seller.
3. **Prove** — Buyer retries with an `X-PAYMENT` header carrying the tx hash.
4. **Verify & settle** — The seller's facilitator confirms the transfer on-chain
   (right token, recipient, amount; not already spent) and returns the resource.

Full write-up and code walkthrough: [`docs/x402-demo.md`](docs/x402-demo.md).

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
  snek_token.vy        the SNEK ERC-20 — settlement asset for the demo
x402/
  types.py             PaymentRequirements / PaymentPayload / SettlementReceipt
                       + the base64-JSON X-PAYMENT header codec
  chain.py             ChainClient protocol; Web3ChainClient (anvil) +
                       FakeChainClient (tests)
  facilitator.py       verify-and-settle logic + replay guard
  seller_agent.py      http.server service exposing the 402-gated /insight
  buyer_agent.py       the autonomous 402 → pay → retry client loop
script/
  deploy.py            Moccasin deploy script for the token
  run_x402_demo.py     orchestrates deploy + fund + serve + buy; prints transcript
tests/
  test_token.py        SNEK token behaviour
  test_x402.py         header codec + facilitator rules (no chain needed)
docs/
  x402-demo.md         detailed walkthrough + mapping to production x402
```

## How this maps to real x402

| Aspect | This demo | Production x402 |
|---|---|---|
| Settlement asset | `SNEK` (this repo's token) | USDC (typically) |
| Chain | local anvil (chain id 31337) | Base, Solana, etc. |
| Transport | real HTTP `402` + `X-PAYMENT` headers | same |
| Payment proof | hash of a plain ERC-20 `transfer` | a **signed EIP-3009 authorization** the server submits — buyer needs no gas |
| Facilitator | in-process; reads chain to verify | often a separate hosted verify/broadcast service |

The chief simplification is the payment proof: production x402 has the buyer
*sign* an authorization the server pulls, removing a round-trip and the need for
the buyer to hold gas. The `402` handshake, header format, and verification here
are otherwise true to the protocol. See [`docs/x402-demo.md`](docs/x402-demo.md)
for the details.

## Formatting

```bash
uv run ruff check . --fix
uv run ruff check --select I --fix
uv run mamushi contracts/
```
