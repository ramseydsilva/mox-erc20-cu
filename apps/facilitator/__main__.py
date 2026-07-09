"""Run the facilitator service standalone:

    FACILITATOR_KEY=0x... SELLERS="gilded-fork=http://127.0.0.1:8100" python -m apps.facilitator

Config via env: ANVIL_RPC (default http://127.0.0.1:8545), FACILITATOR_KEY (the
key that submits authorizations and pays gas), TOKEN_ADDRESS (deployed SNEK, for
the read-only balance endpoint), SELLERS ("id=url,id=url"), HOST,
FACILITATOR_PORT. Assumes the SNEK token is already deployed and the sellers are
configured with its address; the orchestrated launcher that deploys the token and
funds the buyer is Phase 3.
"""

from __future__ import annotations

import os

import uvicorn

from apps.facilitator import build_facilitator_app
from market import Web3ChainClient


def _parse_sellers(raw: str) -> dict[str, str]:
    sellers = {}
    for pair in raw.split(","):
        if "=" in pair:
            sid, url = pair.split("=", 1)
            sellers[sid.strip()] = url.strip()
    return sellers


def main():
    chain = Web3ChainClient(os.environ.get("ANVIL_RPC", "http://127.0.0.1:8545"))
    facilitator_wallet = chain.add_account(os.environ["FACILITATOR_KEY"])
    sellers = _parse_sellers(os.environ.get("SELLERS", ""))
    app = build_facilitator_app(chain=chain, facilitator_wallet=facilitator_wallet,
                                sellers=sellers, token=os.environ["TOKEN_ADDRESS"])
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("FACILITATOR_PORT", "8090")))


if __name__ == "__main__":
    main()
