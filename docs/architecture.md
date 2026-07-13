# Architecture & Codebase Walkthrough

A tour of the project for someone new to it — assuming **intermediate programming**
experience but only **basic blockchain** knowledge. Blockchain jargon is explained
in 🧱 sidebars as we go; there's a glossary at the end.

For the product/UI angle see [`web-ui.md`](web-ui.md); for the protocol details see
[`x402-demo.md`](x402-demo.md); for the backend/API + deployment reference see
[`web-console.md`](web-console.md). This doc is the "how does it all fit together"
map.

## The shape of it

Four layers stacked on top of each other:

```
┌─────────────────────────────────────────────────────────────┐
│  web/        Console + autonomous agent (FastAPI + a SPA)     │  ← what you open at :8000
├─────────────────────────────────────────────────────────────┤
│  x402/       The payment protocol (buyer, seller, settle)     │  ← the interesting part
├─────────────────────────────────────────────────────────────┤
│  contracts/  The SNEK token (Vyper smart contract)            │  ← the money
├─────────────────────────────────────────────────────────────┤
│  anvil       A local throwaway blockchain (the ledger)        │  ← started by the app itself
└─────────────────────────────────────────────────────────────┘
   Dockerfile + (separate repo) k8s/ArgoCD = how it's deployed
```

## The one-sentence mental model

**An AI agent has its own wallet and pays a seller for something over HTTP — without
ever holding gas or sending a transaction itself — by *signing* a payment, which the
seller then submits to the blockchain.** Everything in the repo exists to make that
sentence true.

Three actors:

- **Operator** (you) — registers agents and sets their spending limits in the console.
- **Agent / buyer** — has a wallet, wants to buy something, *signs* to pay.
- **Seller** — sells a resource (`/insight`, or a restaurant table), submits the
  payment on-chain, and pays the gas.

---

## Layer 1 — The token (`contracts/snek_token.vy`)

A **smart contract** written in **Vyper** (a Python-like language for the Ethereum
VM). It defines **SNEK**, the settlement currency.

> 🧱 **ERC-20:** the standard interface for a fungible token (like a currency) — a
> contract holding a ledger `balanceOf[address] → amount` plus `transfer(to, amount)`.
> SNEK is built on [snekmate](https://github.com/pcaversaccio/snekmate)'s audited
> ERC-20, so the basics aren't reimplemented.

The part we added is **EIP-3009**: `transferWithAuthorization`,
`receiveWithAuthorization`, `cancelAuthorization`, and an `authorizationState`
mapping.

> 🧱 **Gasless transfers — the key idea.** Normally, to move tokens *you* send a
> transaction and pay **gas** (the network fee, in ETH). EIP-3009 flips that: the
> holder **signs a message off-chain** ("I authorize moving 10 SNEK to Bob, valid
> until 3pm, nonce abc123") — no transaction, no gas. *Anyone* can then submit that
> signature via `transferWithAuthorization(...)`; the contract checks the signature,
> that the nonce is unused, and that the time window is open, then moves the tokens —
> and the **submitter** pays the gas. It's the same standard real USDC uses, and it's
> why our buyer agent can hold **zero gas** and still pay.

Signatures are verified with **EIP-712** (structured-data signing, so the signature is
bound to this exact contract, chain, amount, and recipient). `authorizationState` is
the **replay guard**: each random nonce is spendable exactly once.

---

## Layer 2 — The x402 protocol (`x402/`)

The heart of the project: the machinery that turns "an HTTP request" into "a settled
on-chain payment." [x402](https://www.coinbase.com/developer-platform/discover/launches/x402)
revives the dormant **HTTP `402 Payment Required`** status code for machine payments.

| File | What it is |
|---|---|
| `types.py` | The data "on the wire": `PaymentRequirements` (the seller's quote), `PaymentPayload` (the buyer's signed authorization), `SettlementReceipt`. Plus the base64-JSON codec for the HTTP headers. |
| `eip3009.py` | The **buyer's signing** — builds the EIP-712 typed-data message and signs it with the agent's key (`eth_account`). |
| `chain.py` | Talking to the blockchain behind a `ChainClient` interface. Two impls: **`Web3ChainClient`** (real — talks to anvil over JSON-RPC) and **`FakeChainClient`** (in-memory, for fast tests). |
| `facilitator.py` | The seller's "verify + settle" role: submits the buyer's signed authorization on-chain (`transferWithAuthorization`), paying gas, and surfaces revert reasons. |
| `seller_agent.py` | A tiny `http.server` that hosts **Services** behind the x402 paywall: returns `402` with a price, verifies the `X-PAYMENT` header, delivers the goods. Also serves the seller's landing page at `/`. |
| `buyer_agent.py` | The buyer's loop: `GET` → got `402`? → sign → retry with `X-PAYMENT`. It **signs but never broadcasts** — that's the gasless property. |
| `restaurant.py` | A concrete `Service` — "The Gilded Fork" — with pricing that varies by date/time/party. |

> 🧱 **Why two chain clients?** Real chain interaction is slow and needs a running
> node, so tests use `FakeChainClient` (a Python dict pretending to be a ledger) for
> speed, while the live app uses `Web3ChainClient`. Both implement the same
> `ChainClient` interface, so the rest of the code doesn't know which it's talking to —
> ordinary dependency injection.

### The handshake (this is the whole protocol)

```
buyer ──GET /insight──────────────▶ seller
      ◀── 402 + PaymentRequirements ──   "10 SNEK, pay to 0xSeller, here's the EIP-712 domain"
   [buyer SIGNS an EIP-3009 authorization off-chain — no tx, no gas]
buyer ──GET /insight + X-PAYMENT──▶ seller        (X-PAYMENT = the signed authorization)
                  [seller's facilitator submits transferWithAuthorization on-chain, pays gas]
                  [the SNEK contract verifies sig + nonce + window, moves the tokens]
      ◀── 200 + the goods + receipt ──
```

---

## Layer 3 — The web console (`web/`)

Wraps the protocol in a product: register an agent, fund it, set its limits, watch it
pay.

| File | What it is |
|---|---|
| `app.py` | **FastAPI backend.** On startup does "one-command bring-up": starts anvil, deploys SNEK, starts the seller. Exposes the REST API (`/api/agents`, `/fund`, `/policy`, `/pay`, `/quote`, `/run-goal`, `/replay`) and serves the single-page app. |
| `agents.py` | The **`AgentRegistry`** (in-memory dict of agents), the **`Agent`** (holds a freshly-generated wallet keypair), and the **`SpendingPolicy`** — the *mandate* (max per payment, daily cap, allowed sellers). The registry **enforces the mandate before any payment is signed**. |
| `autonomous.py` | The **Claude-driven agent**: a tool-use loop where Claude is given a goal + tools (`list_services`, `get_status`, `buy`, `done`) and decides what to buy. Claude never touches the network — it requests tools and the backend executes them. |
| `static/` | The browser UI: `index.html` + `app.js` + `styles.css` — the console at `:8000`. |

> 🧱 **Where the wallet lives:** registering an agent generates a random Ethereum
> keypair held **in memory** (`agents.py`). It holds fake SNEK on a throwaway chain, so
> that's acceptable here — but it is *not* how you'd custody real funds (tracked as a
> production-hardening issue).

The **mandate** is the product's real substance: every purchase is checked against the
spending policy *before* the agent signs. An over-limit request is refused and never
becomes a signature — whether you click "buy" or the autonomous agent decides to.

---

## Layer 4 — Deployment

- **`Dockerfile`** — packages everything into one image: Python + the `anvil` binary +
  the compiled token. `CMD python -m web.app` boots the whole stack.
- **Separate repo `ramseydsilva/cloud`** — Kubernetes manifests (Deployment + Service +
  Ingress) synced by **ArgoCD** (GitOps: merge → it deploys), gated behind Keycloak
  SSO, served at `ai-wallet.ramseydsilva.com`. The autonomous agent's
  `ANTHROPIC_API_KEY` flows from AWS SSM → a Kubernetes Secret → the pod's env.

> 🧱 **anvil** is a local, in-memory Ethereum node (from the Foundry toolkit) — a
> throwaway blockchain for development. The app starts a fresh one each run, deploys
> SNEK to it, and it resets when the process dies. That's why the demo is "ephemeral":
> agents and balances do not survive a restart.

---

## Follow the money: one full purchase, end to end

Ties every layer together. Say the agent buys the `/insight` report (10 SNEK):

1. **Console** (`app.py` `/pay`) → `_run_purchase` first asks the **`AgentRegistry`** to
   check the **mandate** (`agents.py`). Over-limit → denied, stop.
2. **Buyer** (`buyer_agent.py`) does `GET /insight` against the **seller**
   (`seller_agent.py`).
3. **Seller** computes the price and returns `402` with `PaymentRequirements`
   (`types.py`).
4. **Buyer** signs an EIP-3009 authorization (`eip3009.py`) with the agent's key —
   **off-chain, no gas** — and retries with the `X-PAYMENT` header.
5. **Seller's facilitator** (`facilitator.py`) submits `transferWithAuthorization`
   on-chain via `Web3ChainClient` (`chain.py`), paying the gas.
6. **SNEK contract** (`snek_token.vy`) verifies the signature + nonce + time window and
   moves 10 SNEK from agent → seller.
7. Seller returns `200` + the report. The console records the spend and streams it into
   the activity feed.

Net result: SNEK moved, **the agent's ETH never changed** (gasless), and the spend
stayed within its mandate.

---

## Running it & where to look first

- **Run:** `uv run mox compile` (builds the token artifact), then
  `uv run python -m web.app` → open `http://127.0.0.1:8000`. The seller's own landing
  page is on a separate port printed in the startup log (the `seller: http://127.0.0.1:<port>/insight` line).
- **Tests** (`tests/`, run `uv run pytest`):
  - `test_token.py`, `test_eip3009.py` — the contract, tested on **boa** (an in-memory
    EVM, no anvil needed).
  - `test_x402.py` — the facilitator/codec against `FakeChainClient`.
  - `test_web.py`, `test_autonomous.py` — the console endpoints and the Claude loop.
- **Reading order to learn it:** [`web-ui.md`](web-ui.md) → [`x402-demo.md`](x402-demo.md)
  → then `x402/buyer_agent.py` + `x402/seller_agent.py` (short, and they *are* the
  handshake) → `contracts/snek_token.vy` (the EIP-3009 functions).

---

## Glossary

| Term | Plain meaning |
|---|---|
| **ERC-20** | Standard token (currency) contract |
| **gas** | Network fee (paid in ETH) to send a transaction |
| **EIP-712** | Standard for signing structured data so a signature binds to a specific contract/chain/values |
| **EIP-3009** | "Sign to pay" — authorize a transfer off-chain; someone else submits it and pays gas |
| **x402** | HTTP `402 Payment Required` revived as a machine-payment protocol |
| **anvil** | Local throwaway Ethereum node (Foundry) |
| **boa / titanoboa** | In-memory EVM for fast contract tests in Python |
| **web3** | Library to talk to a real chain over JSON-RPC |
| **mandate / SpendingPolicy** | The spending limits you grant an agent |
| **facilitator** | The party that submits the signed payment on-chain (and pays gas) |
| **nonce** | A one-time number; here, a random value that makes each signed authorization spendable once |
