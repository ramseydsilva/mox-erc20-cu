"""A no-network x402 facilitator client for offline demos and tests.

Implements the official SDK's async ``FacilitatorClient`` protocol
(``verify`` / ``settle`` / ``get_supported``). It **rubber-stamps** verification
and returns a **synthetic** settlement receipt without ever touching a chain — so
the *real* x402 client and the *real* seller middleware run end to end with no
RPC, no funded wallet, and no network access. This is what keeps our test-suite
and the offline demo hermetic after the migration to real rails.

Real cryptographic verification + on-chain settlement happen only in **live**
mode, where the seller is pointed at a real facilitator (``x402.org`` on testnet
or Coinbase's CDP facilitator on mainnet) via ``HTTPFacilitatorClient``.
"""

from __future__ import annotations

import itertools

from x402.schemas import (
    SettleResponse,
    SupportedKind,
    SupportedResponse,
    VerifyResponse,
)

# Base Sepolia. We keep a real testnet CAIP-2 id even offline so the SDK's exact
# scheme resolves the real USDC asset + EIP-712 domain from its static config
# (no RPC) and the buyer produces a genuine signature — only settlement is faked.
DEFAULT_NETWORK = "eip155:84532"


class FakeFacilitatorClient:
    """Offline stand-in for a real x402 facilitator. Tracks calls so tests and
    the observer can assert on what was verified/settled."""

    def __init__(self, network: str = DEFAULT_NETWORK):
        self.network = network
        self.verified: list = []
        self.settled: list = []
        self._seq = itertools.count(1)

    async def verify(self, payload, requirements) -> VerifyResponse:
        self.verified.append(requirements)
        return VerifyResponse(is_valid=True, payer=_payer(payload))

    async def settle(self, payload, requirements) -> SettleResponse:
        n = next(self._seq)
        self.settled.append(requirements)
        return SettleResponse(
            success=True,
            transaction="0x" + f"{n:064x}",  # deterministic synthetic tx hash
            network=self.network,
            payer=_payer(payload),
        )

    def get_supported(self) -> SupportedResponse:
        return SupportedResponse(
            kinds=[SupportedKind(x402_version=2, scheme="exact", network=self.network)]
        )


def _payer(payload) -> str | None:
    return getattr(payload, "payer", None)
