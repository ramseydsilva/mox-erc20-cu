"""Facilitator gateway (us) — the thin middleman.

Publishes a **directory** of the services its registered sellers offer and acts
as a **transparent x402 gateway**: buyers run the 402 → sign → retry handshake
through us and we relay it to the target seller (which settles via a real
facilitator). We hold no funds or keys and settle nothing ourselves; our value is
discovery + relay + a live **observer** of the exchange.
"""

from apps.facilitator.app import build_gateway_app

__all__ = ["build_gateway_app"]
