# Development chains — offline → local anvil → Tenderly → Base Sepolia

The demo settles x402 payments in one of three modes (`MODE` env var). Same
buyer, same seller, same mandate — only who verifies/settles and where changes:

| | `offline` (default) | `chain` | `live` |
|---|---|---|---|
| Chain | none | yours: anvil / Tenderly | Base Sepolia (public) |
| Facilitator | in-memory fake | SDK's own, in-process, against your RPC | hosted `x402.org` |
| Settlement | fabricated tx hash | **real** `transferWithAuthorization` | **real**, on Basescan |
| Asset | none | any EIP-3009 token (SNEK by default) | testnet USDC |
| Funding | n/a | auto (deployer bankrolls wallets) | Circle faucet |
| Needs network | no | no (local anvil) | yes |

## `chain` on a local anvil

```bash
anvil                                          # terminal 1 — throwaway chain
uv run python -m script.setup_chain            # deploys SNEK, prints the exports
export MODE=chain TOKEN_ADDRESS=0x...          # from the line it prints
uv run python -m apps.demo                     # or: uv run python -m web.app
```

What happens: the SNEK token (this repo's Vyper ERC-20 — it implements
EIP-3009's `transferWithAuthorization`, so it stands in for USDC at 18
decimals) is deployed from anvil's prefunded account #0, which then also plays
facilitator: the SDK's real facilitator implementation runs in-process against
your RPC, doing full verification (signature, recipient, amount, validity
window, nonce, balance) and broadcasting genuine settlement transactions.
Buyers are bankrolled automatically: the demo funds its buyer with $100
test-USD, and the web console funds each newly registered agent
(`AGENT_FUND_USD`, default 100 — set 0 to disable).

Environment knobs (all read in `apps/chain.py`): `RPC_URL`, `NETWORK`
(default `eip155:31337`), `TOKEN_ADDRESS`, `TOKEN_NAME` / `TOKEN_VERSION` /
`TOKEN_DECIMALS` (EIP-712 domain of the token; defaults match SNEK),
`FACILITATOR_KEY` (default anvil account #0), and `BUYER_KEY` to bring your
own funded buyer.

`tests/test_chain_mode.py` covers this end-to-end (skipped unless `anvil` is
installed).

## `chain` on a Tenderly Virtual TestNet

Same mode, different RPC — and you get the *real* USDC contract by forking
Base mainnet:

1. In Tenderly: create a Virtual TestNet forking **Base mainnet**; copy its
   admin RPC URL.
2. Fund a buyer and the gas-paying facilitator key with the cheatcodes:
   `tenderly_setErc20Balance` (USDC for the buyer) and `tenderly_setBalance`
   (ETH for the facilitator).
3. Run with USDC's real domain:

```bash
export MODE=chain RPC_URL=https://virtual.base.rpc.tenderly.co/<id>
export NETWORK=eip155:8453   # or the custom chain id you gave the fork
export TOKEN_ADDRESS=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913  # Base USDC
export TOKEN_NAME="USD Coin" TOKEN_VERSION=2 TOKEN_DECIMALS=6
export FACILITATOR_KEY=0x<key-you-funded-with-eth>
export BUYER_KEY=0x<key-you-gave-usdc>
uv run python -m apps.demo
```

No `setup_chain` needed — the token is already there. Note the console's
auto-funding uses a plain `transfer` from `FACILITATOR_KEY`, so either give
that key USDC too, or fund agents via the cheatcode and set `AGENT_FUND_USD=0`.

## `live` on Base Sepolia

The real rails: hosted facilitator, public chain, faucet USDC.

```bash
# fund the buyer address at https://faucet.circle.com (Base Sepolia USDC);
# the buyer needs NO ETH — the facilitator pays gas.
MODE=live SELLER_WALLET=0x<address-you-control> BUYER_KEY=0x<funded-key> \
  INSIGHT_PRICE='$0.10' RESERVE_BASE_FEE_USD=1 RESERVE_PER_GUEST_USD=0.25 \
  uv run python -m apps.demo
```

The price knobs (`INSIGHT_PRICE`, `RESERVE_BASE_FEE_USD`,
`RESERVE_PER_GUEST_USD`) default to the demo's $10/$31 story; dial them down
on a faucet budget so one grant funds dozens of purchases. Settlements show up
under your seller address on https://sepolia.basescan.org.

Console caveat in live mode: registered agents get fresh random wallets that
you must faucet-fund by hand (watch the wallet address in the UI), and keys
live only in process memory — a restart strands the remainder.
