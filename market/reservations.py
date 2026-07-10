"""The Gilded Fork — a demo restaurant seller with USD demand pricing.

Post-migration version of the restaurant service: prices a table reservation in
**USD** (settled as USDC by the x402 rails), varying with demand (weekend,
dinner peak) and party size. Pricing is a pure function of the request, so the
402 quote and the paid re-request always agree. Same formula as the pre-migration
demo, so a Friday dinner for two still quotes $31.
"""

from __future__ import annotations

import datetime
import hashlib
import os

from market.catalog import Service

RESERVE_PATH = "/reserve"
RESTAURANT_NAME = "The Gilded Fork"
# Tunable so faucet-funded live runs can charge a dollar or two per booking
# (e.g. RESERVE_BASE_FEE_USD=1 RESERVE_PER_GUEST_USD=0.25). Quotes stay in
# whole dollars; defaults match the tests ("a Friday dinner for two is $31").
BASE_FEE_USD = float(os.environ.get("RESERVE_BASE_FEE_USD", "12"))
PER_GUEST_USD = float(os.environ.get("RESERVE_PER_GUEST_USD", "2"))


def quote_dollars(date_str, time_str, party) -> tuple[int, str]:
    """Price a reservation in whole USD. Pure + deterministic; raises ValueError
    on bad input. Demand multipliers: dinner peak 18:00–20:59 ×1.6, lunch
    11:00–13:59 ×1.1; weekend (Fri/Sat/Sun) ×1.4; plus a per-guest surcharge."""
    if not date_str or not time_str or party is None:
        raise ValueError("date, time and party are required")
    day = datetime.date.fromisoformat(str(date_str))  # YYYY-MM-DD
    try:
        hour, _minute = (int(p) for p in str(time_str).split(":"))
    except ValueError as exc:
        raise ValueError("time must be HH:MM (24h)") from exc
    if not 0 <= hour <= 23:
        raise ValueError("time must be HH:MM (24h)")
    party = int(party)
    if not 1 <= party <= 12:
        raise ValueError("party must be between 1 and 12")

    multiplier = 1.0
    if 18 <= hour < 21:
        multiplier *= 1.6  # dinner peak
    elif 11 <= hour < 14:
        multiplier *= 1.1  # lunch
    if day.weekday() in (4, 5, 6):  # Fri, Sat, Sun
        multiplier *= 1.4

    dollars = round(BASE_FEE_USD * multiplier + PER_GUEST_USD * party)
    desc = (f"Table for {party} at {RESTAURANT_NAME} on {date_str} {time_str} "
            f"(${dollars})")
    return dollars, desc


def price_str(params: dict) -> str:
    """Adapt the reservation price to the x402 ``"$X.XX"`` price string."""
    dollars, _desc = quote_dollars(params.get("date"), params.get("time"),
                                   params.get("party"))
    return f"${dollars}.00"


def fulfill_reservation(params: dict) -> dict:
    dollars, _desc = quote_dollars(params.get("date"), params.get("time"),
                                   params.get("party"))
    seed = f"{params['date']}|{params['time']}|{params['party']}"
    digest = hashlib.sha256(seed.encode()).hexdigest()
    return {
        "restaurant": RESTAURANT_NAME,
        "confirmation": "R-" + digest[:6].upper(),
        "table": 1 + int(digest[6:8], 16) % 24,
        "when": f"{params['date']} {params['time']}",
        "party": int(params["party"]),
        "price_usd": dollars,
    }


def pricing_rules() -> dict:
    """Human/agent-readable pricing rules, surfaced in the directory."""
    return {
        "restaurant": RESTAURANT_NAME,
        "currency": "USD",
        "base_booking_fee": BASE_FEE_USD,
        "per_guest_surcharge": PER_GUEST_USD,
        "multipliers": {
            "dinner_peak_18_21": 1.6,
            "lunch_11_14": 1.1,
            "weekend_fri_sat_sun": 1.4,
        },
        "rounding": "whole USD",
        "params": {"date": "YYYY-MM-DD", "time": "HH:MM (24h)", "party": "1-12"},
        "note": "Price = round(base x demand multipliers) + per-guest surcharge.",
    }


def restaurant_service() -> Service:
    return Service(
        resource=RESERVE_PATH,
        name=RESTAURANT_NAME,
        fulfill=fulfill_reservation,
        price=price_str,
        kind="parameterized",
        pricing=pricing_rules(),
        description="Reserve a table — price varies by date, time and party size.",
    )


LANDING_HTML = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{RESTAURANT_NAME}</title>
<style>
  body {{ font-family: Georgia, serif; max-width: 40rem; margin: 4rem auto;
          padding: 0 1rem; color: #2b2118; background: #f4f1ea; }}
  h1 {{ font-size: 2.2rem; margin-bottom: .2rem; }}
  .muted {{ color: #8a7d6a; }} code {{ background: #e9e3d6; padding: 1px 5px; }}
</style></head>
<body>
  <h1>{RESTAURANT_NAME}</h1>
  <p class="muted">Seasonal plates · open Tue–Sun · reservations settled over x402</p>
  <p>Reserve a table by paying with a signed authorization — no card, no account:</p>
  <p><code>GET /reserve?date=YYYY-MM-DD&amp;time=HH:MM&amp;party=N</code></p>
  <p>Pricing varies by demand: dinner and weekends cost more, and there's a small
  per-guest surcharge. You'll get a <code>402</code> with the exact USDC quote, then
  a confirmation once payment settles.</p>
  <p class="muted">A demo seller for the ai-wallet x402 console.</p>
</body></html>"""
