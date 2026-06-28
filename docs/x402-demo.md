# x402 Agent-to-Agent Payment Demo

A runnable demonstration of two AI agents transacting over the **x402** protocol,
settling in this repo's own `SNEK` ERC-20 token on a local **anvil** chain.

It's a faithful local stand-in for production x402: real HTTP `402` responses,
real `X-PAYMENT` / `X-PAYMENT-RESPONSE` headers, and a real on-chain transfer
doing the settlement. The only differences from "real life" are the settlement
asset (`SNEK` instead of USDC) and the chain (anvil instead of Base/Solana).

## The cast

| Agent | Role | Wallet |
|---|---|---|
| **Buyer agent** | Wants a paid resource; pays autonomously | anvil account[2] |
| **Seller agent** | Sells `/insight` behind an x402 paywall | anvil account[1] |
| Deployer | Mints the `SNEK` supply, funds the buyer | anvil account[0] |

## The flow

```
buyer ──GET /insight───────────────▶ seller
      ◀── 402 Payment Required ──────        (body: x402 "accepts" requirements)
   [buyer pays: SNEK.transfer(seller, 10) on anvil]  →  tx 0x…
buyer ──GET /insight + X-PAYMENT────▶ seller
                                      [facilitator verifies the transfer on-chain]
      ◀── 200 OK + X-PAYMENT-RESPONSE         (body: the insight report + receipt)
```

1. **Quote.** Buyer requests the resource. Seller replies `402` with a JSON body
   containing the x402 `accepts` array — scheme, network, token address, `payTo`
   address, and price.
2. **Pay.** Buyer reads the requirements and makes a real on-chain `SNEK.transfer`
   to the seller's wallet, getting a transaction hash.
3. **Prove.** Buyer retries the request with an `X-PAYMENT` header (base64-JSON
   carrying payer, amount, and the tx hash).
4. **Verify & settle.** The seller's **facilitator** checks the transfer on-chain
   (right token, recipient, amount; confirmed; not already spent) and returns
   `200` with the resource and an `X-PAYMENT-RESPONSE` receipt.
5. **Replay guard.** A redeemed tx hash is burned, so the same payment can't be
   spent twice — the demo then proves this by re-presenting it and getting a
   rejection.

## Running it

```bash
# 1. start a local chain (any terminal)
anvil

# 2. run the demo
uv run python script/run_x402_demo.py
```

You'll see a colour-coded transcript of the two agents' conversation, the tx
hash, and balances moving from `buyer 100 / seller 0` to `buyer 90 / seller 10`
SNEK.

## Code layout

```
x402/
  types.py          PaymentRequirements, PaymentPayload, SettlementReceipt
                    + the base64-JSON header codec
  chain.py          ChainClient protocol; Web3ChainClient (real, anvil) and
                    FakeChainClient (in-memory, for tests)
  facilitator.py    verify-and-settle logic + replay guard
  seller_agent.py   http.server service exposing the 402-gated /insight endpoint
  buyer_agent.py    the autonomous 402 → pay → retry client loop
script/
  run_x402_demo.py  orchestrates deploy + fund + serve + buy, prints transcript
tests/
  test_x402.py      codec round-trip + facilitator rules (no anvil needed)
```

## How this maps to real x402 — and what's simplified

| Aspect | This demo | Production x402 |
|---|---|---|
| Settlement asset | `SNEK` (this repo's token) | USDC (typically) |
| Chain | local anvil (chain id 31337) | Base, Solana, etc. |
| Transport | real HTTP `402` + `X-PAYMENT` headers | same |
| Payment proof | hash of a plain ERC-20 `transfer` | a **signed EIP-3009 `transferWithAuthorization`** payload — the server/facilitator can pull the funds, so the buyer never needs gas or a prior tx |
| Facilitator | in-process; reads chain to verify | often a separate hosted service that verifies **and broadcasts** the payment |
| Scheme name | `exact-erc20-transfer` | `exact` |

The biggest real-world difference is step 2: production x402 has the client
**sign** an authorization that the server submits, rather than the client
sending its own on-chain transfer first. That removes a round-trip and means the
buyer doesn't need native gas. The verification, header format, and `402`
handshake shown here are otherwise true to the protocol.

## Tests

```bash
uv run pytest tests/test_x402.py -q
```

These run against the in-memory `FakeChainClient`, so no anvil node is required.
They cover the header codec and the security-relevant facilitator rules:
successful settlement, underpayment, wrong recipient, forged tx hash, and replay.
