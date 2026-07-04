"""x402 — a faithful, self-contained implementation of the HTTP-402 agent-payment
protocol, used as a shared library by the three independent services (buyer,
facilitator, seller).

x402 is the HTTP 402 ("Payment Required") protocol popularised by Coinbase for
letting software agents pay for resources on-chain without a human in the loop.
This package models the same flow against this repo's ``SNEK`` ERC-20 on a local
anvil chain instead of USDC on Base.

Public surface (import these from ``x402``):

* **wire types** — ``PaymentRequirements`` (the seller's quote), ``PaymentPayload``
  (the buyer's signed authorization), ``SettlementReceipt``, and the base64-JSON
  header codec.
* **signing / recovery** — ``sign_authorization`` (buyer), ``recover_signer`` and
  ``verify_authorization`` (seller-side, off-chain), plus ``Authorization`` /
  ``new_nonce``.
* **chain** — the ``ChainClient`` protocol, ``Web3ChainClient`` (anvil) and
  ``FakeChainClient`` (tests).
* **settlement** — ``Facilitator`` (submit on-chain + pay gas).
* **selling** — ``Service`` / ``SellerConfig`` and the ``insight_service`` builder.
* **buying** — ``BuyerAgent`` (the 402 -> sign -> retry client loop).

Layering rule: ``x402`` depends only on third-party libs (web3, eth_account) — it
must never import the application packages (``web``, ``apps``). Those depend on
it, not the other way around.
"""

from market.buyer_agent import BuyerAgent, PaymentDeclined, PurchaseOutcome
from market.chain import ChainClient, FakeChainClient, Transfer, Web3ChainClient
from market.eip3009 import (
    Authorization,
    SignedAuthorization,
    new_nonce,
    recover_signer,
    sign_authorization,
)
from market.facilitator import Facilitator, VerificationResult
from market.seller_agent import (
    PRICE_WEI,
    RESOURCE_PATH,
    SellerConfig,
    SellerServer,
    Service,
    insight_service,
)
from market.types import (
    SCHEME,
    PaymentPayload,
    PaymentRequirements,
    SettlementReceipt,
    decode_payment_header,
    decode_receipt_header,
    encode_payment_header,
    encode_receipt_header,
)
from market.verify import verify_authorization

__all__ = [
    # wire types
    "SCHEME",
    "PaymentRequirements",
    "PaymentPayload",
    "SettlementReceipt",
    "encode_payment_header",
    "decode_payment_header",
    "encode_receipt_header",
    "decode_receipt_header",
    # signing / recovery / verification
    "Authorization",
    "SignedAuthorization",
    "new_nonce",
    "sign_authorization",
    "recover_signer",
    "verify_authorization",
    # chain
    "ChainClient",
    "Web3ChainClient",
    "FakeChainClient",
    "Transfer",
    # settlement
    "Facilitator",
    "VerificationResult",
    # selling
    "Service",
    "SellerConfig",
    "SellerServer",
    "insight_service",
    "RESOURCE_PATH",
    "PRICE_WEI",
    # buying
    "BuyerAgent",
    "PurchaseOutcome",
    "PaymentDeclined",
]
