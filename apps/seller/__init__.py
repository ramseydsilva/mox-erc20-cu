"""Seller service — a standalone x402 seller.

Hosts one or more services, prices requests, **verifies** the buyer's signed
authorization off-chain (no chain access), and fulfils after the facilitator has
settled. It never submits transactions or holds gas.
"""

from apps.seller.app import build_seller_app

__all__ = ["build_seller_app"]
