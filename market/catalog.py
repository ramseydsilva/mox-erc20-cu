"""Payment-agnostic marketplace catalog (post-migration to the official x402 SDK).

A ``Service`` describes one thing a seller sells: the resource path, how it's
priced, and how it's fulfilled after payment settles. Pricing is expressed in
**USD** — either a flat price string (``"$10.00"``) or a callable
``params -> "$X.XX"`` for services whose price depends on the request (e.g. a
restaurant). This module carries **no** payment/settlement logic: the x402 SDK
handles the money; this is purely the seller's product definition, consumed by
``apps/seller`` (to build the resource server) and surfaced in the directory.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Union

# A flat USD price string, or a function of the request params returning one.
Price = Union[str, Callable[[dict], str]]

INSIGHT_PATH = "/insight"
# Tunable so faucet-funded live runs can charge dimes instead of dollars
# (e.g. INSIGHT_PRICE='$0.10'). Default matches the tests and offline demo.
INSIGHT_PRICE = os.environ.get("INSIGHT_PRICE", "$10.00")


@dataclass
class Service:
    """One sellable resource.

    ``fulfill(params) -> dict`` produces the delivered payload after settlement.
    ``price`` is a ``"$X.XX"`` string (flat) or a ``params -> "$X.XX"`` callable
    (parameterized). ``pricing`` carries human/agent-readable rules for
    parameterized services (shown in the directory).
    """

    resource: str
    name: str
    fulfill: Callable[[dict], dict]
    price: Price
    description: str = ""
    kind: str = "flat"  # "flat" | "parameterized"
    pricing: dict | None = None


def insight_service() -> Service:
    """The flat-price 'market insight' service."""

    def fulfill(_params: dict) -> dict:
        return {
            "report": "Agentic-commerce flows on stablecoin rails are trending up.",
            "confidence": 0.87,
            "as_of": "2026-06-26",
        }

    return Service(
        resource=INSIGHT_PATH,
        name="Market insight",
        fulfill=fulfill,
        price=INSIGHT_PRICE,
        kind="flat",
        description="One premium market-insight report, machine-readable.",
    )
