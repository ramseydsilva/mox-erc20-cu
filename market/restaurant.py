"""A demo restaurant seller: reserve a table over x402, priced by date/time/party.

This is a concrete x402 ``Service`` for the marketplace — "The Gilded Fork" — that
quotes a table-reservation price varying with demand (weekend, dinner peak) and
party size, settles via the same signed EIP-3009 flow, and returns a reservation
confirmation. Pricing is a pure function of the request, so the 402 quote and the
paid re-request always agree.
"""

from __future__ import annotations

import datetime
import hashlib

from market.seller_agent import Service

ONE = 10**18
RESERVE_PATH = "/reserve"
RESTAURANT_NAME = "The Gilded Fork"
BASE_FEE_SNEK = 12  # base booking fee, in whole SNEK
PER_GUEST_SNEK = 2


def quote_price(date_str: str, time_str: str, party) -> tuple[int, str]:
    """Price a reservation. Pure + deterministic. Raises ValueError on bad input.

    Returns (amount_in_wei, human description). Demand multipliers:
      dinner peak 18:00–20:59 ×1.6, lunch 11:00–13:59 ×1.1; weekend (Fri/Sat/Sun)
      ×1.4; plus a per-guest surcharge. Rounded to whole SNEK for a clean demo.
    """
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

    price_snek = round(BASE_FEE_SNEK * multiplier + PER_GUEST_SNEK * party)
    desc = (f"Table for {party} at {RESTAURANT_NAME} on {date_str} {time_str} "
            f"({price_snek} SNEK)")
    return price_snek * ONE, desc


def _fulfill(query: dict) -> dict:
    wei, _desc = quote_price(query.get("date"), query.get("time"), query.get("party"))
    seed = f"{query['date']}|{query['time']}|{query['party']}"
    digest = hashlib.sha256(seed.encode()).hexdigest()
    return {
        "restaurant": RESTAURANT_NAME,
        "confirmation": "R-" + digest[:6].upper(),
        "table": 1 + int(digest[6:8], 16) % 24,
        "when": f"{query['date']} {query['time']}",
        "party": int(query["party"]),
        "price_snek": wei // ONE,
    }


def restaurant_service() -> Service:
    return Service(
        resource=RESERVE_PATH,
        name=RESTAURANT_NAME,
        quote=lambda q: quote_price(q.get("date"), q.get("time"), q.get("party")),
        fulfill=_fulfill,
        kind="parameterized",
        pricing=pricing_rules(),
    )


def pricing_rules() -> dict:
    """Human/agent-readable pricing rules, surfaced in the UI and to the agent."""
    return {
        "restaurant": RESTAURANT_NAME,
        "currency": "SNEK",
        "base_booking_fee": BASE_FEE_SNEK,
        "per_guest_surcharge": PER_GUEST_SNEK,
        "multipliers": {
            "dinner_peak_18_21": 1.6,
            "lunch_11_14": 1.1,
            "weekend_fri_sat_sun": 1.4,
        },
        "rounding": "whole SNEK",
        "params": {"date": "YYYY-MM-DD", "time": "HH:MM (24h)", "party": "1-12"},
        "note": "Price = round(base x demand multipliers) + per-guest surcharge.",
    }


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
  per-guest surcharge. You'll get a <code>402</code> with the exact quote, then a
  confirmation once payment settles.</p>
  <p class="muted">A demo seller for the ai-wallet x402 console.</p>
</body></html>"""
