"""Seller service — a standalone x402 resource server.

Hosts one or more services (from ``market.catalog``), prices each request (flat
or dynamic), and gates it behind the official x402 middleware. It never verifies
signatures or settles — that's delegated to the facilitator client. See
``apps.seller.x402_app.build_x402_seller_app``.
"""

from apps.seller.x402_app import build_x402_seller_app

__all__ = ["build_x402_seller_app"]
