# Roadmap — from demo to governed agent payments

Where the project stands and what ships next, in order. Issue numbers refer to
[github.com/ramseydsilva/ai-wallet/issues](https://github.com/ramseydsilva/ai-wallet/issues).

## Shipped

| What | Issues / PRs |
|---|---|
| x402 demo: buyer + seller + EIP-3009 settlement, web console | #1–#5 (closed) |
| Restaurant seller with demand pricing | #13 (closed) |
| Three-party topology: independent buyer / gateway / seller, autonomous Claude buyer, launcher + observer | #16 (closed) via PRs #17–#20 |
| Migration to the **official x402 SDK**; settlement on real rails (x402.org / CDP), gateway out of the funds path | PRs #21–#25 |
| `MODE=chain`: real on-chain settlement on a chain you control; anvil/Tenderly; E2E tests | — |
| Deployed stack: console (SSO) · observer · seller · **public chain RPC** · Otterscan explorer · SNEK faucet · hackathon hub | ai-wallet/observer/restaurant/rpc/explorer/faucet/hackathon`.ramseydsilva.com` |
| **Buyer MCP server**: Claude Code buys under a mandate; keys + policy on the user's machine | #26 (closed) |
| **Console as control plane**: wallet-signature agent auth, remote mandates (expiry + intent), live tighten/revoke | #27 (closed) — first slices of #12 and #10 |

## Phase 0 — proof on public rails *(closes #9)*

One verified live purchase on **Base Sepolia**: `MODE=live` with a
faucet-funded buyer key and dime-sized prices, Basescan link as the receipt.
Everything is wired; this is a run, not a build.

## Next — paid MCP tools, seller side *(#6)*

The counterpart: expose seller services as MCP tools gated by HTTP 402, so an
agent pays per call. With #26 this completes the loop — agents both buy and
sell over MCP.

## Later

- **#10** — richer AP2-style mandates (intent scoping, expiries, categories)
- **#8** — guided presenter mode (the hackathon hub is the first slice)
- **#7** — multi-seller marketplace + agent-to-agent payments
- **#14** — reservation escrow contract (deposit, no-show forfeiture)
- **#12** — production custody (KMS / co-signing / on-chain spend limits) —
  the point where the mandate stops being software-at-the-signing-boundary
  and becomes binding
