"""Buyer client — a standalone buyer party with its own wallet.

Discovers what's for sale from the facilitator's directory, then buys by pointing
the x402 client loop (``x402.BuyerAgent``) at the facilitator's relay. It only
ever **signs** — the facilitator settles and pays gas.
"""

from apps.buyer.client import BuyerClient

__all__ = ["BuyerClient"]
