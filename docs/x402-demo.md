# x402 Agent-to-Agent Payment Demo (EIP-3009)

A runnable demonstration of two AI agents transacting over the **x402** protocol,
settling in this repo's `SNEK` ERC-20 token on a local **anvil** chain — using
**EIP-3009 signed authorizations**, the same mechanism real x402 uses with USDC.

The headline property: the **buyer agent holds zero ETH** and never sends a
transaction. It *signs* an authorization off-chain; the **seller submits it and
pays the gas**. That is what makes x402 practical for autonomous agents — no
native gas token to manage, and the payment rides along in a single
request/response round-trip.

## The cast

| Agent | Role | Wallet |
|---|---|---|
| **Buyer agent** | Wants the resource; **signs** to pay (0 ETH) | a fresh random key |
| **Seller agent** | Sells `/insight`; **submits** the authorization, pays gas | anvil account[1] |
| Deployer | Mints `SNEK`, funds the buyer with SNEK only | anvil account[0] |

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

1. **Quote** — Buyer requests the resource; seller returns `402` with the x402
   `accepts` requirements, including the EIP-712 domain (`name`, `version`) the
   buyer must sign over.
2. **Sign** — Buyer builds an EIP-3009 `TransferWithAuthorization` (payer, payee,
   amount, validity window, random nonce) and signs it with its key. No chain
   interaction.
3. **Prove** — Buyer retries with the signed authorization in the `X-PAYMENT`
   header.
4. **Submit & settle** — The seller's facilitator submits
   `transferWithAuthorization` on-chain. The **token contract** verifies the
   signature, rejects reused nonces, and enforces the time window; the seller
   pays the gas. On success it returns the resource and a receipt.

## Running it

```bash
anvil                                    # terminal 1 — local chain
uv run mox compile                       # if out/ isn't built yet
uv run python script/run_x402_demo.py    # terminal 2
```

You'll see the buyer sign with a zero-ETH wallet, the seller submit and pay gas,
balances move `buyer 100→90 SNEK` / `seller 0→10 SNEK` with the **buyer's ETH
untouched**, and a re-sent authorization rejected on-chain as a replay.

## Code layout

```
contracts/
  snek_token.vy     SNEK ERC-20 + EIP-3009 (transferWithAuthorization,
                    receiveWithAuthorization, cancelAuthorization)
x402/
  types.py          PaymentRequirements / PaymentPayload / SettlementReceipt
                    + base64-JSON header codec
  eip3009.py        EIP-712 typed-data signing of the authorization (buyer side)
  chain.py          ChainClient protocol; Web3ChainClient (anvil) +
                    FakeChainClient (tests)
  facilitator.py    submits the authorization; surfaces on-chain rejections
  seller_agent.py   http.server service exposing the 402-gated /insight
  buyer_agent.py    the autonomous 402 → sign → retry client loop (no chain)
script/
  run_x402_demo.py  orchestrates deploy + fund + serve + buy; prints transcript
tests/
  test_eip3009.py   contract-level: signature, replay, expiry, payee checks (boa)
  test_x402.py      agent layer: header codec + facilitator orchestration (fake chain)
  test_token.py     SNEK token behaviour
```

## How this maps to real x402

| Aspect | This demo | Production x402 |
|---|---|---|
| Settlement asset | `SNEK` (this repo's token) | USDC (typically) |
| Chain | local anvil (chain id 31337) | Base, Solana, etc. |
| Transport | real HTTP `402` + `X-PAYMENT` headers | same |
| Payment proof | **signed EIP-3009 authorization** | same (`exact` scheme) |
| Buyer needs gas | **no** | no |
| Round-trips | **one** (payment in the retried request) | one |
| Replay protection | **on-chain nonce** in the token contract | same |
| Facilitator | in-process; submits + pays gas | often a separate hosted verify/submit service |

The remaining differences are environmental (token + chain) and architectural
(a real deployment usually runs the facilitator as a separate service that the
resource server calls). The payment mechanism itself — a signed EIP-3009
authorization that a third party submits — matches production x402.

### EIP-3009 in the token

`snek_token.vy` reuses the EIP-712 domain snekmate already builds for `permit`
(so signatures verify against the contract's `DOMAIN_SEPARATOR()`), and adds the
EIP-3009 surface:

- `transferWithAuthorization(...)` — anyone may submit; funds move payer → payee.
- `receiveWithAuthorization(...)` — only the payee may submit (front-running
  protection).
- `cancelAuthorization(...)` — a signer voids an unused nonce.
- `authorizationState(authorizer, nonce)` — the on-chain replay guard.

## Tests

```bash
uv run pytest -q                 # all tests
uv run pytest tests/test_x402.py -q   # agent layer only (no chain needed)
```

`test_eip3009.py` exercises the real contract on boa's in-memory EVM (a buyer key
signs; a *different* account submits), covering signature recovery, the replay
guard, the validity window, tampering, and the `receiveWithAuthorization` payee
check. `test_x402.py` covers the agent/facilitator orchestration against the
in-memory fake chain.
