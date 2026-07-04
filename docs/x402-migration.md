# Migrating to the official x402 rails

We originally hand-rolled the entire x402/EIP-3009 payment primitive (signing,
verification, on-chain settlement) in a local package. This documents the
migration to the **official `x402` SDK** (x402 Foundation, PyPI `x402==2.14.0`)
plus a real **facilitator** that does verify+settle, so we stop maintaining
crypto/settlement code and keep only our differentiation (autonomous buyer,
marketplace/directory, observer, spending mandates, seller business logic).

**Locked decisions:** Base Sepolia testnet via the free public facilitator
(`https://x402.org/facilitator`, no CDP keys); our facilitator stays a
transparent **gateway** (directory + relay + observer); a hermetic **offline
mode** is retained via a fake facilitator.

## Phase A spike — findings (verified against the installed SDK)

The spike stood up the real SDK seller middleware + real SDK client against a
`FakeFacilitatorClient`, fully offline. Everything below is confirmed by running
code (`tests/test_x402_sdk.py`), not docs.

### Package / name collision
- The SDK imports as top-level **`x402`** — the exact name of our old local
  package. They cannot coexist. **Resolved** by renaming our package
  `x402/ → market/` (a pure, behavior-preserving rename; the 52-test suite stayed
  green). `import x402` now resolves to the SDK; `market` is ours.

### Real import paths (the docs' `x402.http.middleware.fastapi` path is correct;
some class names differ)
```python
from x402 import x402ResourceServer, x402ClientSync            # async server, sync client
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.http.types import RouteConfig, PaymentOption
from x402.http.clients.requests import x402_requests
from x402.mechanisms.evm.exact.register import (
    register_exact_evm_server, register_exact_evm_client,      # helpers > manual scheme wiring
)
from x402.mechanisms.evm.signers import EthAccountSigner
from x402.schemas import VerifyResponse, SettleResponse, SupportedResponse, SupportedKind
```

### Seller wiring
```python
server = x402ResourceServer(facilitator_client)   # facilitator_client = HTTPFacilitatorClient | FakeFacilitatorClient
register_exact_evm_server(server, "eip155:84532")
routes = {"GET /insight": RouteConfig(accepts=[PaymentOption(
    scheme="exact", pay_to=wallet, price="$0.01", network="eip155:84532")])}
app.add_middleware(PaymentMiddlewareASGI, routes=routes, server=server)
```

### Dynamic pricing (the restaurant) — natively supported ✅
`PaymentOption.price` accepts a callable `DynamicPrice = Callable[[HTTPRequestContext], Price]`.
Read query params off the context adapter; return a `"$X.XX"` string:
```python
def price_reserve(ctx):
    params = ctx.adapter.get_query_params() or {}
    return f"${compute(params):.2f}"
```
Confirmed: `?party=4` at $0.10/guest → the 402 quotes `400000` atomic USDC (6dp).
**No need for the lower-level server API** we planned as a fallback.

### The wire (what our gateway/observer/quote read)
- **402 (unpaid):** requirements ride in the base64 **`payment-required`** header
  (JSON: `{x402Version, resource:{url,description,mimeType}, accepts:[{scheme,
  network, asset, amount, payTo, maxTimeoutSeconds, extra:{name,version}}]}`).
  Price for `quote()` = `accepts[0].amount` (atomic units). The body is `{}`.
- **200 (paid):** the settlement receipt rides in the base64 **`payment-response`**
  header (JSON: `{success, transaction, network}`). The observer reads the tx here.

### Offline mechanism (why no RPC is needed)
The exact-EVM **server** scheme resolves the USDC asset address + EIP-712 domain
(`name="USDC"`, `version="2"`) from **static `NETWORK_CONFIG` constants** for
`eip155:84532` — no chain call to build the 402. EIP-3009 **signing** is pure
EIP-712 typed-data signing — no chain call. So with a fake facilitator that
stubs verify/settle, the entire real path runs with zero network. Real crypto
verification + settlement occur only in live mode against a real facilitator.

### Fake facilitator contract
`apps/testing/fake_facilitator.py` implements the SDK `FacilitatorClient`
protocol: **async** `verify(payload, requirements) -> VerifyResponse(is_valid=True)`,
**async** `settle(...) -> SettleResponse(success=True, transaction=<synthetic>, network)`,
**sync** `get_supported() -> SupportedResponse(kinds=[exact @ network])`. It records
calls so tests/observer can assert on them.

### Bonus found for later phases
- `register_exact_evm_client(client, signer, networks=None, policies=[...])` exposes
  a client-side **`policies`** hook + `client.register_policy(...)`. Candidate for
  the spending **mandate** in Phase C (alongside/instead of our quote-then-check).
- The SDK ships a paywall UI + Bazaar discovery metadata (`RouteConfig.service_name/
  tags/icon_url`) — potentially relevant to our directory/observer later.

## Status
- **Phase A (done):** SDK installed; collision resolved; `FakeFacilitatorClient`
  + one green offline E2E test (flat + dynamic) on the real SDK.
- **Phase B (done):** seller is a real x402 resource server.
  - New payment-agnostic domain modules: `market/catalog.py` (`Service`,
    `insight_service`, USD pricing) and `market/reservations.py` (The Gilded Fork,
    USD demand pricing + fulfilment — same formula, so a Friday dinner for two
    still quotes **$31** → `31_000_000` atomic USDC).
  - `apps/seller/x402_app.py::build_x402_seller_app` mounts each Service as a
    payment-protected route via `PaymentMiddlewareASGI` (flat string price, or a
    `DynamicPrice` callable reading query params), plus an unpaid `/services`
    catalog for the directory and an optional `/` landing page.
  - `apps/seller/facilitator_client.py::make_facilitator_client(mode)` →
    `FakeFacilitatorClient` (offline) or `HTTPFacilitatorClient` (live, x402.org).
  - `apps/seller/__main__.py` now runs the real seller (`MODE=offline|live`).
  - Tests: `tests/test_seller_x402.py` (catalog, landing, flat + dynamic purchase,
    fulfilment) — real SDK client + our real catalog + fake facilitator.
  - **Additive by design:** the old seller (`apps/seller/app.py`, `market/seller_agent.py`,
    `market/restaurant.py`) is untouched so the topology/demo/web suites stay green;
    it's deleted once the buyer (C) and gateway (D) stop speaking the old contract.
- **Phase C (done):** buyer on the SDK + spending mandate.
  - `apps/buyer/x402_client.py::X402BuyerClient` — holds a wallet, `discover()`s
    from a directory (absolute `buy_url`s, so it works against a seller's
    `/services` now and a gateway's `/directory` in Phase D), `quote()`s via an
    unpaid 402 read, and `buy()`s via `x402_requests` (the SDK auto-signs +
    retries). Returns `PurchaseOutcome(paid_usd, resource, tx_hash, network)`.
  - `apps/buyer/mandate.py` — USD `SpendingPolicy` (max per payment, daily cap,
    seller allowlist) + `Mandate`. Enforced **before signing**, SDK-agnostically:
    `buy()` quotes → `mandate.check()` → denies (`PaymentDeclined`) or pays →
    `record()`. This is the governance x402 itself doesn't provide.
  - Tests: `tests/test_buyer_x402.py` — discover / quote / flat + dynamic buy, and
    mandate denial (per-payment, daily cap, allowlist) against the real seller +
    fake facilitator.
  - Additive: the legacy `BuyerClient` + the shared autonomous loop (still coupled
    to the old wei outcome) are untouched; the loop flips onto `X402BuyerClient`
    in Phase D when the old vertical is deleted.
- **Phase D (done):** gateway + demo + the flip, plus deletions.
  - **A transparent payment relay proved infeasible — and that's correct.** The
    official x402 client refuses to pay a resource whose URL it didn't request
    (an anti-MITM protection), so a middleman can't sit in the payment path. We
    took the pre-approved fallback: **the buyer pays the seller directly**
    (canonical x402), and our facilitator becomes a pure **discovery + observer**
    gateway — which fits "a thin middleman that never touches funds" even better.
  - `apps/facilitator/app.py::build_gateway_app` — `/directory` (absolute
    seller `buy_url`s), `GET/POST /events` (the buyer streams its activity to the
    live feed), `/` observer. No chain client, no keys.
  - `apps/demo.py` — rewritten: `build_topology` (facilitator-agnostic) +
    `MODE=offline` (fake facilitator, no network — default) / `MODE=live`
    (Base Sepolia via x402.org, `BUYER_KEY` holds testnet USDC).
  - Autonomous loop flipped to USD + the new `PurchaseOutcome`; `X402BuyerClient`
    narrates each purchase to the observer.
  - Tests rewritten onto the new stack: `test_topology.py` (directory, flat +
    dynamic purchase, mandate denial, autonomous booking, observer feed),
    `test_demo_launcher.py`, `test_buyer_autonomous.py`.
  - **Deleted:** `apps/seller/app.py`, `apps/buyer/client.py`, `market/verify.py`,
    `script/run_x402_demo.py`, `tests/test_verify.py`.
- **Phase E (done):** the console is migrated and the primitives are **deleted**.
  - `web/agents.py` — agents now carry a USD `Mandate` (from `apps.buyer.mandate`),
    not a wei `SpendingPolicy`; no chain, no funding, no balances.
  - `web/app.py` — rewritten: brings up a real x402 seller + our gateway
    in-process (offline fake facilitator by default; `MODE=live` for Base Sepolia),
    and each agent buys via a per-agent `X402BuyerClient` with its mandate enforced
    before signing. Reuses `apps.buyer.autonomous` (deleted `web/autonomous.py`).
    Dropped the chain-specific `fund` / balances / on-chain `replay` features.
  - Frontend (`web/static/index.html`, `app.js`) updated for USD + mandate; the
    `styles.css` is reused.
  - **Deleted the ~700 lines this migration was about:** `market/eip3009.py`,
    `chain.py`, `types.py`, `facilitator.py`, `buyer_agent.py`, `seller_agent.py`,
    old `restaurant.py`, plus `tests/test_x402.py`, `test_eip3009.py`,
    `test_autonomous.py`. `market/` is now just `catalog.py` + `reservations.py`.
  - Tests: `tests/test_web.py` rewritten (FastAPI TestClient drives the real
    lifespan bring-up offline): marketplace discovery, mandate denial, settlement,
    dynamic pricing.

## Result

The whole payment primitive is gone; we settle through the real x402 rails. What
remains is our product: the autonomous Claude buyer, the marketplace/directory +
observer gateway, the USD spending mandates, and the seller business logic. The
Vyper SNEK token (`contracts/`, `script/deploy.py`, `tests/test_token.py`) is the
repo's original ERC-20 and is kept as-is — it's independent of the x402 app layer.
