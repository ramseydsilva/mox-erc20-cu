"""The facilitator as a **discovery + observer** gateway (post-migration).

We are deliberately *not* in the payment path. The official x402 client refuses
to pay a resource whose URL it didn't request (an anti-MITM protection), so a
transparent payment relay is neither possible nor desirable — and we never wanted
to touch funds anyway. Settlement is buyer → seller directly, via the seller's
real facilitator (x402.org / CDP). Our value is the marketplace surface:

* ``GET /directory``  -> aggregated catalog across sellers, each service carrying
                         an **absolute** ``buy_url`` pointing straight at the seller.
* ``GET /events``     -> the live activity feed; ``POST /events`` lets the buyer
                         (or its autonomous loop) stream what it's doing.
* ``GET /``           -> the observer dashboard (directory + live feed).

We hold no funds or keys and have no chain client.
"""

from __future__ import annotations

import itertools
import os
from collections import deque

import requests
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from apps.facilitator.observer import OBSERVER_HTML

_TIMEOUT = 15


class Event(BaseModel):
    actor: str
    text: str


def build_gateway_app(*, sellers: dict[str, str],
                      public_urls: dict[str, str] | None = None,
                      explorer_url: str | None = None) -> FastAPI:
    """``sellers`` maps a seller_id to that seller service's base URL.

    ``public_urls`` optionally overrides the *advertised* base per seller, for
    when the URL we fetch the catalog from (e.g. an in-pod loopback) is not
    the one buyers should pay at. ``explorer_url`` (default: the
    ``EXPLORER_URL`` env var) makes the observer link tx hashes to a block
    explorer.
    """
    app = FastAPI(title="Facilitator gateway")

    if explorer_url is None:
        explorer_url = os.environ.get("EXPLORER_URL", "")
    observer_html = OBSERVER_HTML.replace("__EXPLORER_URL__", explorer_url.rstrip("/"))

    events: deque[dict] = deque(maxlen=500)
    seq = itertools.count(1)

    @app.get("/", response_class=HTMLResponse)
    def observer():
        return observer_html

    @app.get("/events")
    def event_feed(after: int = 0):
        return {"events": [e for e in events if e["seq"] > after]}

    @app.post("/events")
    def push_event(event: Event):
        entry = {"seq": next(seq), "actor": event.actor, "text": event.text}
        events.append(entry)
        return entry

    @app.get("/directory")
    def directory():
        services = []
        for seller_id, base in sellers.items():
            try:
                cat = requests.get(f"{base}/services", timeout=_TIMEOUT).json()
            except Exception:  # noqa: BLE001 - a down seller shouldn't break discovery
                continue
            advertised = (public_urls or {}).get(seller_id, base)
            for svc in cat.get("services", []):
                services.append({
                    "seller_id": seller_id,
                    "seller_name": cat.get("seller"),
                    "seller_wallet": cat.get("wallet"),
                    # Absolute: the buyer pays the seller directly (canonical x402).
                    "buy_url": f"{advertised}{svc['resource']}",
                    **svc,
                })
        return {"services": services}

    return app
