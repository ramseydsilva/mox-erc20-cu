"""A tiny faucet for the MODE=chain demo chain: drips the SNEK settlement
token (and a little gas ETH) to any address, with a per-address/IP cooldown.

    MODE-agnostic — it only needs the chain:
    TOKEN_ADDRESS=0x... uv run python -m apps.faucet    # then open :8003

Environment: ``RPC_URL``, ``TOKEN_ADDRESS`` (required), ``FAUCET_KEY``
(defaults to anvil account #0 — the deployer, which holds the supply),
``FAUCET_DRIP_USD`` (default 50), ``FAUCET_COOLDOWN_S`` (default 300),
``FAUCET_HOST``/``FAUCET_PORT`` (default 127.0.0.1:8003), and optional
``EXPLORER_URL`` to link the drip tx.
"""

from __future__ import annotations

import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from apps.chain import ANVIL_KEY_0, DEFAULT_RPC_URL, ChainSettings, fund_wallet, token_balance_usd

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SNEK faucet</title>
<style>
  body { margin:0; min-height:100vh; display:grid; place-items:center;
         background:#0B1830; color:#E8EDF6;
         font-family: ui-monospace,'SF Mono',Menlo,Consolas,monospace; }
  .card { width:min(34rem,92vw); padding:2rem 2.2rem; border:1px solid #24344C;
          border-radius:12px; background:#101E31; }
  h1 { font-size:1.3rem; margin:0 0 .4rem; } h1 span { color:#5B9BE6; }
  p { color:#8FA1BA; font-size:.85rem; line-height:1.5; margin:.3rem 0 1.2rem; }
  input { width:100%; box-sizing:border-box; padding:.7rem .8rem; font:inherit;
          color:#E8EDF6; background:#0B1830; border:1px solid #24344C; border-radius:8px; }
  button { margin-top:.8rem; width:100%; padding:.7rem; font:inherit; font-weight:700;
           color:#0B1830; background:#5B9BE6; border:0; border-radius:8px; cursor:pointer; }
  button:disabled { opacity:.5; cursor:wait; }
  #out { margin-top:1rem; font-size:.8rem; line-height:1.6; word-break:break-all;
         color:#8FA1BA; min-height:2.2rem; }
  #out a { color:#5B9BE6; } .ok { color:#7BD88F; } .err { color:#F28B82; }
  code { color:#E8EDF6; }
</style></head><body>
<div class="card">
  <h1>SNEK <span>faucet</span></h1>
  <p>Drips <code>__DRIP__</code> test-USD (SNEK) + a little gas ETH on the
     ai-wallet demo chain (id <code>31337</code>, RPC
     <code>__RPC_PUBLIC__</code>). Play money; chain resets on redeploy.</p>
  <input id="addr" placeholder="0xYourAddress" spellcheck="false">
  <button id="go" onclick="drip()">Drip</button>
  <div id="out"></div>
</div>
<script>
async function drip() {
  const out = document.getElementById('out'), btn = document.getElementById('go');
  const address = document.getElementById('addr').value.trim();
  out.className = ''; out.textContent = 'dripping…'; btn.disabled = true;
  try {
    const r = await fetch('/api/drip', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify({address})});
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || r.status);
    out.className = 'ok';
    out.innerHTML = `sent $${j.dripped_usd} — balance now $${j.balance_usd}` +
      (j.explorer_tx ? ` · <a href="${j.explorer_tx}" target="_blank">view tx</a>` : ` · tx ${j.tx_hash}`);
  } catch (e) { out.className = 'err'; out.textContent = 'error: ' + e.message; }
  btn.disabled = false;
}
</script></body></html>"""


class Drip(BaseModel):
    address: str


def build_faucet_app(settings: ChainSettings, *, faucet_key: str,
                     drip_usd: float, cooldown_s: float,
                     rpc_public_url: str = "", explorer_url: str = "") -> FastAPI:
    app = FastAPI(title="SNEK faucet")
    last: dict[str, float] = {}
    lock = threading.Lock()
    page = (PAGE.replace("__DRIP__", f"{drip_usd:g}")
                .replace("__RPC_PUBLIC__", rpc_public_url or settings.rpc_url))

    @app.get("/", response_class=HTMLResponse)
    def home():
        return page

    @app.post("/api/drip")
    def drip(body: Drip, request: Request):
        from web3 import Web3

        if not Web3.is_address(body.address):
            raise HTTPException(400, "that doesn't look like an EVM address")
        address = Web3.to_checksum_address(body.address)
        ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
              or (request.client.host if request.client else "?"))
        now = time.monotonic()
        with lock:
            wait = max((last.get(k, -1e18) + cooldown_s - now)
                       for k in (address.lower(), f"ip:{ip}"))
            if wait > 0:
                raise HTTPException(429, f"cooling down — try again in {int(wait) + 1}s")
            last[address.lower()] = last[f"ip:{ip}"] = now

        tx_hash = fund_wallet(settings, faucet_key, address, drip_usd)
        _drip_gas(settings, faucet_key, address)
        tx_hash = "0x" + tx_hash.removeprefix("0x")
        return {
            "dripped_usd": drip_usd,
            "tx_hash": tx_hash,
            "balance_usd": token_balance_usd(settings, address),
            "explorer_tx": f"{explorer_url}/tx/{tx_hash}" if explorer_url else "",
        }

    return app


def _drip_gas(settings: ChainSettings, funder_key: str, to: str,
              eth: float = 0.1) -> None:
    """A splash of gas ETH so the recipient can also transact directly (the
    x402 buyer itself never needs it — the facilitator pays settlement gas)."""
    from eth_account import Account
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(settings.rpc_url))
    funder = Account.from_key(funder_key)
    tx = {"from": funder.address, "to": Web3.to_checksum_address(to),
          "value": w3.to_wei(eth, "ether"), "gas": 21_000,
          "gasPrice": w3.eth.gas_price,
          "nonce": w3.eth.get_transaction_count(funder.address)}
    signed = w3.eth.account.sign_transaction(tx, funder.key)
    w3.eth.wait_for_transaction_receipt(w3.eth.send_raw_transaction(signed.raw_transaction))


def main() -> None:
    import uvicorn

    token = os.environ.get("TOKEN_ADDRESS")
    if not token:
        raise SystemExit("the faucet needs TOKEN_ADDRESS (see script/setup_chain.py)")
    settings = ChainSettings(
        network=os.environ.get("NETWORK", "eip155:31337"),
        rpc_url=os.environ.get("RPC_URL", DEFAULT_RPC_URL),
        token_address=token,
        token_name=os.environ.get("TOKEN_NAME", "snek_token"),
        token_version=os.environ.get("TOKEN_VERSION", "1"),
        token_decimals=int(os.environ.get("TOKEN_DECIMALS", "18")),
        facilitator_key=os.environ.get("FACILITATOR_KEY", ANVIL_KEY_0),
    )
    app = build_faucet_app(
        settings,
        faucet_key=os.environ.get("FAUCET_KEY", ANVIL_KEY_0),
        drip_usd=float(os.environ.get("FAUCET_DRIP_USD", "50")),
        cooldown_s=float(os.environ.get("FAUCET_COOLDOWN_S", "300")),
        rpc_public_url=os.environ.get("RPC_PUBLIC_URL", ""),
        explorer_url=os.environ.get("EXPLORER_URL", "").rstrip("/"),
    )
    uvicorn.run(app, host=os.environ.get("FAUCET_HOST", "127.0.0.1"),
                port=int(os.environ.get("FAUCET_PORT", "8003")), log_level="info")


if __name__ == "__main__":
    main()
