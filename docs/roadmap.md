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

## Phase 0 — proof on public rails *(closes #9)*

One verified live purchase on **Base Sepolia**: `MODE=live` with a
faucet-funded buyer key and dime-sized prices, Basescan link as the receipt.
Everything is wired; this is a run, not a build.

## Phase 1 — buyer MCP server, local mandate *(#26)*

The demo centerpiece: Claude Code (or any MCP client) discovers The Gilded
Fork, gets a quote, and pays it — the existing buyer + mandate stack wrapped
as a local MCP server, keys and policy on the user's machine, settlement
appearing live on the observer and explorer. Includes the denial beat: a
purchase over the cap is refused at the signing boundary with the mandate's
reason.

## Phase 2 — console as mandate control plane *(#27, advances #12)*

Agents run anywhere; governance lives in the console. The MCP agent
authenticates with a **wallet signature** (the key it pays with is its
identity), pulls its mandate from the console, and reports every spend. Three
auth planes, kept distinct: humans → Keycloak SSO; agents → wallet signature;
payments → the x402 signature itself.

## Phase 3 — paid MCP tools, seller side *(#6)*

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
