"""Buyer party — a standalone buyer with its own wallet.

Discovers what's for sale from the gateway directory and pays sellers directly via
the official x402 client (``X402BuyerClient``), enforcing an optional spending
``Mandate`` before signing. It only ever **signs** — the seller's facilitator
settles and pays gas.
"""

from apps.buyer.mandate import Mandate, PaymentDeclined, SpendingPolicy
from apps.buyer.x402_client import PurchaseOutcome, X402BuyerClient

__all__ = ["X402BuyerClient", "PurchaseOutcome", "Mandate", "SpendingPolicy",
           "PaymentDeclined"]
