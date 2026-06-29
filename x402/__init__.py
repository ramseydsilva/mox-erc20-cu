"""A minimal, faithful x402 implementation for an agent-to-agent demo.

x402 is the HTTP 402 ("Payment Required") payment protocol popularised by
Coinbase for letting software agents pay for resources on-chain without a human
in the loop. This package models the same flow against this repo's own ``SNEK``
ERC-20 token on a local anvil chain instead of USDC on Base.

The pieces:

* ``types``       -- the on-the-wire shapes (PaymentRequirements, the X-PAYMENT
                     header payload, and the settlement receipt) plus their
                     base64-JSON encoding.
* ``chain``       -- talking to the chain: a ChainClient protocol, a real
                     web3-backed client, and an in-memory fake used by tests.
* ``facilitator`` -- the "verify + settle" role: checks a submitted payment
                     against the requirements and the chain, with a replay guard.
"""

from x402.types import (
    PaymentPayload,
    PaymentRequirements,
    SettlementReceipt,
    decode_payment_header,
    encode_payment_header,
)

__all__ = [
    "PaymentRequirements",
    "PaymentPayload",
    "SettlementReceipt",
    "encode_payment_header",
    "decode_payment_header",
]
