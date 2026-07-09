"""Run a seller service standalone:

    SELLER_WALLET=0x... TOKEN_ADDRESS=0x... python -m apps.seller

Config via env: SELLER_NAME, SELLER_WALLET (address that receives payment — no
private key needed, the seller never signs or settles), TOKEN_ADDRESS, CHAIN_ID,
EIP712_NAME, HOST, SELLER_PORT. The orchestrated multi-process launcher (that
deploys the token and wires ports) is Phase 3.
"""

from __future__ import annotations

import os

import uvicorn

from apps.seller import build_seller_app
from market import insight_service
from market.restaurant import restaurant_service


def main():
    app = build_seller_app(
        name=os.environ.get("SELLER_NAME", "The Gilded Fork"),
        wallet=os.environ["SELLER_WALLET"],
        token=os.environ["TOKEN_ADDRESS"],
        chain_id=int(os.environ.get("CHAIN_ID", "31337")),
        services=[insight_service(), restaurant_service()],
        eip712_name=os.environ.get("EIP712_NAME", "snek_token"),
    )
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("SELLER_PORT", "8100")))


if __name__ == "__main__":
    main()
