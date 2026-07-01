"""Facilitator service (us) — the thin middleman.

Publishes a **directory** of the services its registered sellers offer, presents
an **x402 face** to buyers, **relays** each interaction to the target seller, and
**settles on-chain** — submitting the buyer's signed authorization and paying the
gas (Option A). Buyers and sellers need no chain infrastructure or gas.
"""

from apps.facilitator.app import build_facilitator_app

__all__ = ["build_facilitator_app"]
