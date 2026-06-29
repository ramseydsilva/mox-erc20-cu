# ai-wallet — Product & Interface Guide

**ai-wallet** is the demo product built on top of this repo: a console where a
human operator **registers an AI agent, gives it a wallet and a spending
mandate, and watches it pay for services autonomously** — over the
[x402](https://www.coinbase.com/developer-platform/discover/launches/x402)
protocol, settling in the repo's `SNEK` token, **gaslessly**.

This is the single thorough guide to the whole thing: the interface the operator
uses, the token and protocol machinery underneath it, and the reasoning behind
each design choice. For the command-line walkthrough and the x402 protocol
mapping, see [`x402-demo.md`](x402-demo.md); for the backend/API and Kubernetes
deployment reference, see [`web-console.md`](web-console.md).

- [The idea](#the-idea)
- [Mental model: agents, wallets, mandates](#mental-model-agents-wallets-mandates)
- [The interface, screen by screen](#the-interface-screen-by-screen)
- [What happens underneath: tokens & protocol](#what-happens-underneath-tokens--protocol)
- [A payment, end to end](#a-payment-end-to-end)
- [Design choices & rationale](#design-choices--rationale)
- [Worth knowing](#worth-knowing)
- [Go deeper](#go-deeper)

---

## The idea

Autonomous AI agents increasingly need to *pay* for things — an API call, a data
feed, another agent's service. The open question is how a human stays in
control of money an agent spends without a person in the loop on every
transaction.

ai-wallet answers it the way real agent-payment systems are starting to
(Coinbase AgentKit, Google's AP2): you **register** the agent, **fund** it, and
grant it a **mandate** — explicit, machine-enforced spending limits. The agent
then transacts on its own *within* those limits, and every payment is a
cryptographically signed authorization the agent issues itself. The operator's
job is supervision, not signing.

The demo makes this concrete and visible: you do the registration in a browser
and watch the agent negotiate and pay in real time.

---

## Mental model: agents, wallets, mandates

Three concepts carry the whole product:

- **Agent** — an autonomous actor with its **own wallet** (an Ethereum keypair
  generated at registration). The agent holds funds (`SNEK`) but, crucially,
  **never holds gas** (ETH). It can sign, but it cannot broadcast transactions.
- **Mandate** (the `SpendingPolicy`) — the limits the operator authorizes:
  **max per payment**, a **daily cap**, an optional **seller allowlist**, and how
  long each signed authorization stays valid. This is the trust boundary.
- **Settlement** — when the agent decides to pay, it produces a **signed
  EIP-3009 authorization**; the *seller* submits it on-chain and pays the gas.
  The token contract enforces the signature, a one-time nonce, and the time
  window.

The mandate is checked **before the agent signs anything**. An over-limit or
off-allowlist request is refused and never becomes a signature — that pre-signing
gate is the substance of "registered to pay within limits".

---

## The interface, screen by screen

The console is a single page. The left rail lists your agents; selecting one
opens its panel.

### Top bar — environment

Badges show the live `network`, `chain id`, and the `SNEK` token address the
console is wired to. This grounds the demo: everything you see maps to real
on-chain state.

### Sidebar — your agents

- **Register agent**: type a name, click *Register agent*. The backend generates
  a fresh keypair and the agent appears with its address. That address *is* the
  agent's identity and wallet — there is no shared custody.

### Agent panel — identity & balances

At the top: the agent's name, its (copyable) wallet address, and two balances:

- **SNEK** — its spending power.
- **ETH** — shows **0**, with a green **"gasless"** pill. This is the headline
  property: the agent pays for things while holding **no gas at all**. Watch it
  stay `0` even after a successful purchase.

### 1 · Fund

Top the agent up with `SNEK` from the faucet. Funding moves only `SNEK` — never
ETH — reinforcing that the agent is gasless by construction.

### 2 · Spending mandate

The heart of the product. You set:

- **Max per payment** — the largest single payment allowed.
- **Daily cap** — cumulative spend ceiling; a progress bar shows spent-vs-cap.
- **Authorization validity (seconds)** — how long each signed authorization is
  valid before it expires.
- **Seller allowlist** (checkbox) — restrict the agent to the known seller only.

Save it, and from then on every payment attempt is evaluated against these
limits *first*. To demo the guardrail live: set **max per payment** below the
price and try to buy — the mandate refuses and the agent never signs.

### 3 · Marketplace

The marketplace lists the seller's services, each settled in SNEK over x402:

- **Market insight** — a flat-priced (10 SNEK) report. **Have agent buy** runs the
  full x402 flow.
- **The Gilded Fork** (restaurant) — reserve a table for a price that **varies by
  date, time and party size** (dinner and weekends cost more, plus a per-guest
  surcharge). Pick a date/time/party, hit **Quote** to preview the price, then
  **Have agent book**. It's a real little x402 seller with its own landing page
  (`GET /` on the seller) and a `GET /reserve?date=&time=&party=` endpoint that
  returns the dynamic quote as a `402`.

**Attempt replay** re-sends the agent's last signed authorization (to the same
resource) to demonstrate that it's rejected on-chain. Dynamic pricing makes the
mandate bite: set *max per payment* below the quoted price and the agent refuses
to sign.

### 4 · Autonomous goal

Instead of clicking *buy* yourself, give the agent a goal in plain English
(e.g. *"Buy a market insight if it costs 15 SNEK or less"*) and **Run agent
autonomously**. A Claude-driven loop (Claude Opus 4.8, adaptive thinking) then
decides what to do: it inspects the marketplace and its own wallet/mandate,
reasons about whether a purchase fits the goal and the limits, and — if so —
drives the same x402 settlement. Its reasoning streams into the activity feed
alongside the payment steps.

The mandate is still enforced **before any signature**: the autonomous `buy`
routes through the exact same settlement path as the manual button, so the agent
cannot exceed the limits you set no matter what it decides. (This needs
`ANTHROPIC_API_KEY` set on the server; without it the action returns a clear
503.)

### Activity feed

A live, colour-coded transcript of everything the agent and its counterparties
do, newest at the bottom. Each line is tagged by actor:

| Tag | Who | Example |
|---|---|---|
| **buyer** | the agent | `GET /insight`, `402 received`, `signing authorization (no gas, no tx)` |
| **policy** | the mandate check | `approved by mandate` / `DENIED by mandate: amount 10 SNEK exceeds max per payment 5 SNEK` |
| **seller** | the service | `submitted authorization on-chain, paid gas (tx 0x…)` |
| **agent** | the autonomous Claude loop | `💭 10 SNEK is within budget — buying`, `✅ done — bought the insight` |
| **system** | the console | `funded with 100 SNEK`, `mandate updated` |

Denials and rejections render in red so the safety behaviour is obvious on
stage.

### Safety demos

- **Over-cap buy** → the *policy* line shows a denial; balances don't move.
- **Attempt replay** → the *seller* line shows an on-chain `402: authorization
  already used`. The replay guard lives in the token contract, not the app.

---

## What happens underneath: tokens & protocol

The UI is a thin shell over a real ERC-20 token and a real payment protocol.

### SNEK — the settlement token

`contracts/snek_token.vy` is a Vyper ERC-20 built on
[snekmate](https://github.com/pcaversaccio/snekmate)'s audited modules
(`erc20` + `ownable`). It plays the role USDC plays in production x402: the asset
payments settle in. It started life as the Cyfrin Updraft course token and was
repurposed; the course's planted "bug" and fuzz scaffolding were removed so it's
a clean, legitimate token.

### EIP-3009 — gasless signed authorizations

On top of the standard ERC-20 surface, the token implements **EIP-3009**, the
same standard USDC uses for gasless transfers. This is what lets an agent pay
without holding gas. It adds:

- `transferWithAuthorization(from, to, value, validAfter, validBefore, nonce, v, r, s)`
  — executes a transfer the holder **signed off-chain**; *anyone* may submit it
  and pay the gas.
- `receiveWithAuthorization(...)` — same, but only the payee may submit it
  (front-running protection).
- `cancelAuthorization(...)` — lets a signer void an unused nonce.
- `authorizationState(authorizer, nonce)` — the **on-chain replay guard**:
  EIP-3009 uses *random* nonces, each spendable once.

Two implementation choices keep this correct and small:

- It **reuses the EIP-712 domain** snekmate already builds for `permit` (via the
  `uses: eip712` module) — so signatures verify against the contract's own
  `DOMAIN_SEPARATOR()` with zero chance of divergence.
- It **reuses snekmate's stateless `ecdsa`** module for signature recovery.

The buyer side signs the EIP-712 `TransferWithAuthorization` typed data in
`x402/eip3009.py` using `eth_account`.

### x402 — the handshake

[x402](https://www.coinbase.com/developer-platform/discover/launches/x402)
revives the dormant HTTP **`402 Payment Required`** status code for
machine-to-machine payments:

```
buyer ──GET /insight───────────────▶ seller
      ◀── 402 Payment Required ──────        (body: x402 "accepts" + EIP-712 domain)
   [buyer SIGNS an EIP-3009 authorization off-chain — no tx, no gas]
buyer ──GET /insight + X-PAYMENT────▶ seller     (header: the signed authorization)
                          [seller submits transferWithAuthorization, pays gas;
                           the token contract verifies sig + nonce + time window]
      ◀── 200 OK + X-PAYMENT-RESPONSE         (body: the resource + a receipt)
```

The full protocol mapping (and how this local demo differs from production
x402) is in [`x402-demo.md`](x402-demo.md).

---

## A payment, end to end

What actually happens when you click **Have agent buy**:

1. **Request** — the agent `GET`s the seller's resource.
2. **Quote** — the seller replies `402` with the price, recipient, token, and the
   EIP-712 domain to sign over.
3. **Mandate check** — *before signing*, the console evaluates the quote against
   the agent's `SpendingPolicy` (per-payment max, daily cap, allowlist). If it
   fails, the flow stops here with a `policy: …` denial; **no signature is ever
   produced**.
4. **Sign** — the agent builds an EIP-3009 `TransferWithAuthorization` (amount,
   payee, validity window, fresh random nonce) and signs it with its key.
   No chain interaction, no gas.
5. **Prove** — the agent retries with the signed authorization in the
   `X-PAYMENT` header.
6. **Submit & settle** — the seller submits `transferWithAuthorization`
   on-chain and pays the gas. The token contract verifies the signature, rejects
   reused nonces, and enforces the validity window. On success the agent gets the
   resource and a receipt; the console records the spend against the daily cap.

Net result on screen: SNEK moves from agent to seller, the agent's **ETH stays
`0`**, the daily-cap bar advances, and the activity feed shows the whole
exchange.

---

## Design choices & rationale

| Decision | Why |
|---|---|
| **Settle in the repo's own `SNEK` token** | A real, deployable ERC-20 as a local stand-in for USDC — exercises the genuine token machinery without depending on a public stablecoin. |
| **x402 over a bespoke scheme** | It's the emerging open standard for agent payments and uses real HTTP semantics (`402`, `X-PAYMENT`), so the demo teaches something transferable. |
| **EIP-3009 settlement (not a plain `transfer`)** | Makes the agent **gasless** and the exchange a **single round-trip**, with replay protection enforced **by the token contract** rather than the app — the property that makes agent payments practical. (See the journey from the simpler tx-hash approach in `x402-demo.md`.) |
| **Reuse snekmate's EIP-712 domain + `ecdsa`** | Guarantees the buyer's signatures verify against the contract and avoids re-implementing (and mis-implementing) crypto primitives. |
| **Enforce the mandate _before_ signing** | The trust story: an over-limit request can't even become a signature. This is the product's safety substance, mirroring AP2-style mandates. |
| **FastAPI + vanilla-JS SPA, no build step** | Minimal new dependencies, trivial to run and demo; the backend is a thin layer over the existing `x402/` package. |
| **One-command bring-up (auto-starts anvil)** | `python -m web.app` (or one container) brings up the whole stack — ideal for a live demo and for a single-pod deployment. |
| **Ephemeral, in-pod chain** | A throwaway `anvil` + in-memory agents means every run/restart is a clean slate. No persistence, migrations, or stale state to manage for a demo. |
| **Two test layers (boa + fake chain)** | Contract logic (signatures, replay, expiry) is tested on boa's in-memory EVM; the agent/console orchestration is tested against a `FakeChainClient` — both fast and anvil-free. |

---

## Worth knowing

- **Ephemeral by design.** The deployed pod runs a throwaway in-process `anvil`
  and keeps agents in memory, so **all state resets on every pod restart**.
  That's a feature for a demo — every run is a clean slate; just re-register your
  agent live on stage.
- **Public, no auth.** The hosted console is open to anyone with the URL. That's
  fine here: it's fake `SNEK` on a throwaway chain with no real value or secrets.
  (If it ever needed locking down, it would sit behind the lab's Keycloak/
  oauth2-proxy like pgAdmin.)
- **~No incremental cost to host.** The deployment reuses the lab's existing
  shared ALB and node, so standing it up adds essentially nothing to the bill.
- **The deploy doesn't block on the app PRs.** The container image already bakes
  in all the application code (EIP-3009 + web console), so the cluster can run it
  even while those PRs are still stacked on `mox-erc20-cu`. You'll still want to
  land that stack on GitHub so `main` reflects what's deployed.

---

## Go deeper

- [`x402-demo.md`](x402-demo.md) — the command-line demo, the x402 handshake in
  detail, and how this local setup maps to (and differs from) production x402.
- [`web-console.md`](web-console.md) — backend architecture, the REST API
  reference, and the Kubernetes/ArgoCD deployment.
- [`README.md`](README.md) — the docs index and the full "what we built and why"
  narrative.
