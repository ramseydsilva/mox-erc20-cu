# Foundance hackathon — submission copy

All the copy and assets for ai-wallet's Foundance hackathon entry, kept here so
every field, slide, and banner speaks with one voice. Logo assets live in
[`assets/logo/`](../assets/logo/).

## Tagline

> ai-wallet — an AI agent that discovers, negotiates, and pays for services
> autonomously in USDC over the x402 protocol, governed by a human-granted
> spending mandate.

**Banner tagline:** `AUTONOMOUS AGENT PAYMENTS OVER X402`

## Short description (139 chars)

> An AI agent that discovers, buys, and pays for services autonomously in USDC
> over x402 — every payment governed by a human spending mandate.

## Description — 200-character field (181 chars)

> AI agents that pay for services autonomously in USDC over x402 — every
> purchase gated by a human-granted spending mandate (caps + allowlist). Built
> on the official x402 SDK on Base.

## Description (long)

**ai-wallet** is a working, end-to-end demonstration of autonomous agent
commerce. An AI agent (driven by Claude) discovers services from a live
marketplace, compares prices, decides what to buy, and pays the seller directly
in **USDC** over the **x402 payment protocol** — with no human in the loop and
no gas in the agent's wallet.

What makes it different is **governed autonomy**. Before the agent signs any
payment, the purchase is checked against a **spending mandate** granted by a
human operator: a maximum per payment, a daily cap, and a seller allowlist. An
operator web console lets you register an agent, create its wallet, grant its
mandate, and watch every purchase it makes in real time — approvals and denials
included.

The stack is real, not simulated. It runs on the **official x402 SDK**: sellers
are true x402 resource servers with flat and dynamic (demand-based) pricing,
and settlement uses genuine EIP-3009 signed authorizations verified and settled
by a real facilitator (x402.org) on **Base Sepolia**. Mainnet is a
configuration swap to Coinbase's CDP facilitator. A marketplace gateway
provides service discovery and a live observer dashboard, and is deliberately
kept out of the funds path — the x402 client won't let a middleman intercept a
payment, and neither will we.

The whole system also runs fully **offline** with a fake facilitator, so the
demo — buyer, seller, marketplace, dashboard, and the autonomous purchase loop
— starts with one command, needs no funded wallet, and is covered end-to-end by
tests.

## Vision

AI agents are about to become economic actors. They'll book tables, buy data,
pay for API calls, and negotiate prices — thousands of small transactions that
no human will individually approve. The rails for this can't be a credit card
on file and a prayer; they need to be programmable, auditable, and bounded by
design.

Our vision is that every autonomous agent operates inside a **mandate**: a
cryptographically enforced budget and scope that a human grants, monitors, and
can revoke. The agent gets real purchasing power on open payment rails —
stablecoins, open protocols like x402, no gas, no card networks — while the
human keeps control of *how much*, *where*, and *for what*. ai-wallet is a
working prototype of that future: accountable agent commerce, demonstrated end
to end today.

## Problem statement

AI agents can already decide what to buy — but they can't be trusted to pay.
Today's options are all bad: give the agent your credit card and hope for the
best; keep a human approving every micro-purchase, which destroys the point of
autonomy; or build on closed, custom billing integrations that don't
interoperate between services.

Three problems compound this:

1. **No spending control.** There is no standard way to give an agent a budget
   — a per-payment limit, a daily cap, an allowlist of counterparties — that is
   enforced *before* money moves, not discovered on a statement afterwards.
2. **Payments infrastructure isn't built for machines.** Card networks assume a
   human cardholder; crypto wallets assume the payer holds gas and manages
   keys. Neither fits an agent making frequent, small, machine-speed payments.
3. **No open standard for machine-payable services.** Every service invents its
   own API keys and billing, so an agent can't discover a new service and pay
   for it in one protocol.

x402 — an open protocol that revives HTTP 402 "Payment Required" — solves the
rails: any HTTP service can price a request, and any client can pay it in USDC
with a signed authorization, gaslessly. What's missing is the **governance
layer** on top. ai-wallet supplies it: a mandate engine that gates every
signature, an operator console for granting and monitoring agent budgets, and a
marketplace where agents discover what they're allowed to buy — proving that
agent autonomy and human control are not a trade-off.

## Logo & visual identity

The mark is **"the governed gate"**: the rounded square is the wallet *and* the
mandate — the boundary a human draws around the agent. The large circle is the
agent's USDC; the boundary is deliberately open on one side — payments leave,
but only through the gate the mandate allows — and the small dot is a payment
in flight, already outside the wallet, gasless and signed. Coin blue is USDC's
`#2775CA`; the wordmark is monospace because the project lives in the terminal
and on protocol rails.

| File (in `assets/logo/`) | Use |
|---|---|
| `ai-wallet-mark-512.png` | Hackathon logo upload, avatars |
| `ai-wallet-banner-1280x640.png` | Cover image / social card |
| `ai-wallet-lockup.png` | Slides, README header (transparent) |
| `ai-wallet-mark.svg` / `-dark.svg` | Scalable mark, both grounds |
| `ai-wallet-lockup.svg` / `-dark.svg` | Scalable lockup (system mono font) |
| `ai-wallet-banner.svg` | Editable banner source |

The mark SVGs are pure geometry and render identically everywhere; the
lockup/banner SVGs use the viewer's system monospace font, so prefer the PNGs
for uploads. Palette: ink `#10233F`, mist `#E8EDF6`, USDC blue `#2775CA`
(light) / sky `#5B9BE6` (dark), deep navy `#0B1830` (banner ground).
