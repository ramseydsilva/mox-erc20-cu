"""Run the seller as a real x402 resource server:

    SELLER_WALLET=0x... python -m apps.seller                 # offline (fake facilitator)
    MODE=live SELLER_WALLET=0x... python -m apps.seller       # settles on Base Sepolia via x402.org

Config via env: SELLER_NAME, SELLER_WALLET (address that receives USDC — no
private key needed; the seller never signs or settles), MODE (offline|live,
default offline), NETWORK (CAIP-2, default eip155:84532 = Base Sepolia),
FACILITATOR_URL (override the live facilitator), HOST, SELLER_PORT.
"""

from __future__ import annotations

import os

import uvicorn

from apps.seller.facilitator_client import DEFAULT_NETWORK, make_facilitator_client
from apps.seller.x402_app import build_x402_seller_app
from market.catalog import insight_service
from market.reservations import LANDING_HTML, restaurant_service


def main():
    mode = os.environ.get("MODE", "offline")
    network = os.environ.get("NETWORK", DEFAULT_NETWORK)
    facilitator = make_facilitator_client(mode, network=network,
                                          url=os.environ.get("FACILITATOR_URL"))
    app = build_x402_seller_app(
        name=os.environ.get("SELLER_NAME", "The Gilded Fork"),
        wallet=os.environ["SELLER_WALLET"],
        services=[insight_service(), restaurant_service()],
        facilitator=facilitator,
        network=network,
        landing_html=LANDING_HTML,
    )
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("SELLER_PORT", "8100")))


if __name__ == "__main__":
    main()
