"""Pick the facilitator client the seller settles through.

- ``offline`` (default): ``FakeFacilitatorClient`` — no chain, no network. Keeps
  tests and the offline demo hermetic while running the real seller middleware.
- ``live``: the SDK's ``HTTPFacilitatorClient`` pointed at a real facilitator —
  the free ``x402.org`` facilitator on testnet, or Coinbase's CDP facilitator on
  mainnet (which needs CDP API keys, supplied via ``auth`` later).
- ``chain``: the SDK's *own* facilitator run in-process against an EVM RPC you
  control (local anvil, Tenderly Virtual TestNet). Real verification and real
  on-chain settlement; see ``apps/chain.py`` for the environment it reads.
"""

from __future__ import annotations

DEFAULT_NETWORK = "eip155:84532"  # Base Sepolia
TESTNET_FACILITATOR_URL = "https://x402.org/facilitator"


def make_facilitator_client(mode: str = "offline", *, network: str = DEFAULT_NETWORK,
                            url: str | None = None):
    if mode == "live":
        from x402.http import FacilitatorConfig, HTTPFacilitatorClient

        return HTTPFacilitatorClient(FacilitatorConfig(url=url or TESTNET_FACILITATOR_URL))
    if mode == "chain":
        from apps.chain import chain_settings_from_env, make_chain_facilitator

        return make_chain_facilitator(chain_settings_from_env())
    if mode == "offline":
        from apps.testing import FakeFacilitatorClient

        return FakeFacilitatorClient(network)
    raise ValueError(f"unknown facilitator mode {mode!r} (use 'offline', 'chain' or 'live')")
