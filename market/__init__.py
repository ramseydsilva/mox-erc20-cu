"""Marketplace domain — the seller's product definitions (payment-agnostic).

After the migration to the official x402 SDK, this package holds only what x402
does *not*: the catalog of sellable services and their business logic. All
payment, signing, and settlement is the SDK's job.

* ``Service`` / ``insight_service`` — the service catalog (``market.catalog``).
* ``restaurant_service`` and friends — The Gilded Fork's USD demand pricing +
  fulfilment (``market.reservations``).
"""

from market.catalog import Service, insight_service
from market.reservations import (
    RESERVE_PATH,
    RESTAURANT_NAME,
    pricing_rules,
    quote_dollars,
    restaurant_service,
)

__all__ = [
    "Service",
    "insight_service",
    "restaurant_service",
    "quote_dollars",
    "pricing_rules",
    "RESERVE_PATH",
    "RESTAURANT_NAME",
]
