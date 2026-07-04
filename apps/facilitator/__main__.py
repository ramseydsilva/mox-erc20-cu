"""Run the facilitator gateway standalone:

    SELLERS="gilded-fork=http://127.0.0.1:8100" python -m apps.facilitator

Config via env: SELLERS ("id=url,id=url"), HOST, FACILITATOR_PORT. The gateway is
pure discovery + observer — no chain client, no keys, not in the payment path.
"""

from __future__ import annotations

import os

import uvicorn

from apps.facilitator import build_gateway_app


def _parse_sellers(raw: str) -> dict[str, str]:
    sellers = {}
    for pair in raw.split(","):
        if "=" in pair:
            sid, url = pair.split("=", 1)
            sellers[sid.strip()] = url.strip()
    return sellers


def main():
    sellers = _parse_sellers(os.environ.get("SELLERS", ""))
    app = build_gateway_app(sellers=sellers)
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("FACILITATOR_PORT", "8090")))


if __name__ == "__main__":
    main()
