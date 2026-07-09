# The marketplace demo (on real x402 rails)

This is the "watch it happen" demo of ai-wallet: an autonomous **buyer agent**, a
**seller** service, and our **facilitator gateway**, transacting over the real
[x402](https://x402.org) protocol and settling in **USDC**.

> This replaced the earlier hand-rolled demo. We now use the official `x402` SDK
> and a real facilitator; see [x402-migration.md](x402-migration.md) for the why
> and how. Settlement is real x402/EIP-3009 — we no longer implement it ourselves.

## The parties

```
   ┌──────────────┐     x402 (pay direct)     ┌──────────────┐   verify+settle   ┌───────────────┐
   │  Buyer agent │  ──────────────────────▶  │    Seller     │  ─────────────▶   │  Facilitator   │
   │  (Claude)    │  ◀──────────────────────  │  (x402 server)│  ◀─────────────   │  (x402.org/CDP)│
   └──────┬───────┘                           └──────────────┘                    └───────────────┘
          │ discover / stream activity
          ▼
   ┌──────────────┐
   │  Our gateway │  directory + live observer (NOT in the funds path)
   └──────────────┘
```

- **Buyer** (`apps/buyer`) — holds a wallet, discovers services from our gateway
  directory, and pays the seller **directly** with the official x402 client
  (`X402BuyerClient`): it auto-signs an EIP-3009 authorization and retries. A
  USD spending **mandate** (`apps/buyer/mandate.py`) is checked *before* signing.
  The autonomous variant lets Claude drive discover → price → decide → buy.
- **Seller** (`apps/seller`) — a real x402 resource server (`PaymentMiddlewareASGI`).
  It prices each request (flat or dynamic), and **delegates verify + settle to a
  facilitator**. It never holds keys or gas.
- **Facilitator (real)** — `x402.org` on testnet (free, no keys) or Coinbase's CDP
  facilitator on mainnet. It verifies the signature and settles the USDC transfer
  on-chain, paying the gas.
- **Our facilitator gateway** (`apps/facilitator`) — **us**, the thin middleman:
  a `/directory` aggregating sellers and a live **observer** dashboard. We are
  deliberately *not* in the payment path (the x402 client won't let a middleman
  intercept a payment — an anti-MITM protection), and we never touch funds.

## Why the buyer pays the seller directly

Canonical x402 has the client pay the resource server it's talking to; the
client refuses to pay a resource whose URL differs from the one it requested. So
a transparent payment relay isn't possible — nor wanted. Our value is discovery
(one directory across sellers) and observability (a live feed of the exchange),
not being a toll booth. Settlement stays strictly between buyer, seller, and the
real facilitator.

## The x402 handshake

1. **Discover** — the buyer GETs our `/directory`; each service carries an
   absolute `buy_url` pointing straight at the seller.
2. **402** — the buyer GETs the seller resource; the middleware returns
   `402 Payment Required` with the quote in the `payment-required` header
   (price in atomic USDC, plus `payTo`, `asset`, `network`, EIP-712 domain).
3. **Mandate + sign** — the buyer checks its mandate against the quote, then the
   x402 client signs an EIP-3009 authorization and retries with an `X-PAYMENT` header.
4. **Verify + settle** — the seller asks its facilitator to verify the signature
   and settle the USDC transfer on-chain (the facilitator pays gas).
5. **Fulfil** — the seller returns the goods with a `payment-response` receipt.

## Running it — one command

```bash
# offline (default): fake facilitator, no chain, no network, no funded wallet
uv run python -m apps.demo

# live: settle real testnet USDC on Base Sepolia via x402.org
MODE=live BUYER_KEY=0x<key-holding-base-sepolia-USDC> uv run python -m apps.demo
```

It starts the seller + our gateway, points a buyer at the gateway, runs one
purchase, and leaves the services up. With no API key it runs a fixed scripted
booking (a Friday dinner for two — **$31**); with `ANTHROPIC_API_KEY`/`GOAL` set
the buyer runs autonomously.

### The observer dashboard

Open the gateway URL printed at startup (e.g. `http://127.0.0.1:PORT/`). It shows
the marketplace directory and a **live feed** of the exchange — the buyer streams
each step (signs → settled → delivered) to the gateway's `/events`, colour-coded
by party. (Because we're not in the funds path, the observer is fed by the buyer
rather than by intercepting the payment.)

### For a live run: get testnet USDC

Fund your `BUYER_KEY` address with a little **Base Sepolia USDC** from Circle's
faucet. The buyer needs only USDC — the facilitator pays the gas.

## Running the parties separately

```bash
# seller (offline or MODE=live) — needs only its receiving address
SELLER_WALLET=0x... python -m apps.seller

# gateway (discovery + observer)
SELLERS="gilded-fork=http://seller-host:8100" python -m apps.facilitator

# buyer
FACILITATOR_URL=http://gateway-host:8090 GOAL="Book a table for 4 under $60" \
  BUDGET_USD=60 BUYER_KEY=0x... python -m apps.buyer
```

## Production notes

- **Mainnet:** point the seller at Coinbase's CDP facilitator
  (`api.cdp.coinbase.com/...`, needs CDP API keys) and use `eip155:8453` (Base
  mainnet) with real USDC.
- **Custody:** the buyer uses an `eth_account` local key via `EthAccountSigner`.
  Real deployments want managed custody (KMS/HSM) — orthogonal to this migration.

## What's tested (offline, no network)

- `tests/test_topology.py` — the full stack: directory, flat + dynamic-price
  purchase, mandate denial, autonomous booking, and the observer feed.
- `tests/test_seller_x402.py` — the seller as a real resource server.
- `tests/test_buyer_x402.py` — the buyer client + mandate.
- `tests/test_demo_launcher.py` — the one-command launcher wiring.
- `tests/test_x402_sdk.py` — the raw SDK handshake against the fake facilitator.
