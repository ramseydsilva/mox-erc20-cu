# The three-party topology demo

This is the "watch it happen" demo of ai-wallet as it would work in the real
world: three independent parties — a **buyer agent**, a **facilitator** (us), and
a **seller service** — transacting over HTTP with the x402 / EIP-3009 protocol,
settling in SNEK on a local chain.

It is the culmination of the topology refactor (Phases 0–3). Earlier the whole
demo ran in one process; now each party is a separate service that only knows the
others through HTTP, which is what makes the trust model real.

## The three parties

```
   ┌──────────────┐        HTTP + x402         ┌──────────────────┐        HTTP        ┌──────────────┐
   │  Buyer agent │  ───────────────────────▶  │   Facilitator    │  ──────────────▶   │    Seller    │
   │  (Claude)    │  ◀───────────────────────  │      (us)        │  ◀──────────────   │  service     │
   └──────────────┘                            └──────────────────┘                    └──────────────┘
    holds the wallet,                           directory + relay,                       sets prices,
    signs authorizations,                       settles ON-CHAIN and                     verifies the
    never touches the chain                     PAYS THE GAS                             signature, fulfils
```

- **Buyer** (`apps/buyer`, `apps/buyer/autonomous.py`) — holds a wallet funded
  with SNEK. It discovers services from the facilitator directory, prices them,
  and **signs** an EIP-3009 authorization to pay. It never broadcasts a
  transaction and never needs gas. The autonomous variant lets Claude drive the
  whole loop against a goal + budget.
- **Facilitator** (`apps/facilitator`) — **us**, the thin middleman. It
  aggregates a directory across sellers, relays the x402 handshake, has the
  seller verify each signature, then **submits the signed authorization on-chain
  and pays the gas** (this is "Option A"). It never holds the buyer's key.
- **Seller** (`apps/seller`) — sets prices (flat or parameterized, e.g. a
  restaurant priced by date/time/party), **verifies the signature** off-chain as
  its gate, and fulfils once the facilitator confirms settlement. It has no chain
  client of its own.

Why split them? Because it makes the security boundaries honest: the buyer alone
can sign, the seller alone decides what it will accept, and the facilitator can
move money on-chain but can never forge a payment — every settlement carries a
signature only the buyer could have produced.

## The x402 handshake, end to end

For `GET /buy/{seller}/{resource}` on the facilitator:

1. **Quote** — facilitator asks the seller to price the resource; with no payment
   attached it returns `402 Payment Required` + the `PaymentRequirements`.
2. **Sign** — the buyer builds an EIP-3009 `Authorization` for exactly that deal
   and signs it (EIP-712), sending it back in an `X-PAYMENT` header.
3. **Verify** — the facilitator relays the payment to the seller's `/verify`; the
   seller recovers the signer and checks it matches the payer, amount, recipient,
   and time window.
4. **Settle** — the facilitator submits `transferWithAuthorization` on-chain and
   pays the gas. The token contract enforces the signature, nonce (replay guard),
   and validity window authoritatively.
5. **Fulfil** — the seller delivers the goods; the facilitator returns them to the
   buyer with an `X-PAYMENT-RESPONSE` receipt header.

## Running it — one command

```bash
uv run python -m apps.demo
```

This starts anvil (if not already running), deploys SNEK, funds a fresh buyer
with 100 SNEK, brings up the seller and facilitator on their own threads, then
runs one narrated purchase and leaves the services up.

- **No API key** → it runs a fixed scripted booking (a Friday dinner for two at
  The Gilded Fork, 31 SNEK) so the demo always works offline.
- **`ANTHROPIC_API_KEY` set** (or `GOAL="..."`) → the buyer runs **autonomously**:
  Claude discovers, prices, and books within its budget.

### The observer dashboard

Open the facilitator URL printed at startup (e.g. `http://127.0.0.1:PORT/`). It's
a self-contained page (`apps/facilitator/observer.py`) that shows the marketplace
directory and a **live feed of every relay step** — buyer presents a signature,
seller verifies, facilitator settles + pays gas, seller fulfils — colour-coded by
which party acted. The facilitator records these in an in-memory feed exposed at
`GET /events`; the page polls it once a second.

### Driving more purchases

While the services are up, point another buyer at the facilitator:

```bash
FACILITATOR_URL=http://127.0.0.1:PORT GOAL="Book a table for 4 next Friday under 60 SNEK" \
  uv run python -m apps.buyer
```

## Running the parties separately

Each party has its own entrypoint, so you can run them on different hosts:

```bash
# seller (needs only its receiving address — it never signs or settles)
SELLER_NAME="The Gilded Fork" SELLER_WALLET=0x... TOKEN_ADDRESS=0x... python -m apps.seller

# facilitator
FACILITATOR_KEY=0x... TOKEN_ADDRESS=0x... SELLERS="gilded-fork=http://seller:8100" \
  python -m apps.facilitator

# buyer
FACILITATOR_URL=http://facilitator:8090 GOAL="..." python -m apps.buyer
```

## How this maps to production

- **Chain** — the local anvil + SNEK stands in for a real network + USDC (#9).
  The facilitator's settlement path is the only piece that touches the chain.
- **Custody** — the demo buyer holds an in-memory keypair. Real agents need
  managed custody (KMS/HSM) and enforced spending mandates before signing (#12).
- **Discovery** — the facilitator directory is a stand-in for a real service
  registry; the x402 402-quote handshake is unchanged from the spec.

## What's tested

- `tests/test_topology.py` — the three parties as real HTTP servers: directory,
  flat + dynamic-price purchases, autonomous-buyer booking, bad-signature
  rejection.
- `tests/test_demo_launcher.py` — `build_topology` brings up a working topology
  against a FakeChainClient; the facilitator records buyer/seller/facilitator
  events and serves the observer page.
- `tests/test_buyer_autonomous.py` — the Claude buyer loop offline with a scripted
  client.
