"""The spending mandate an operator grants an autonomous buyer.

This is the governance layer that x402 itself does NOT provide: x402 moves money;
it has no opinion on *which* agent may pay *what*, to *whom*, within *what*
limits. The mandate is enforced by the buyer **before** it signs — the agent
never authorizes a payment that violates its policy.

Amounts are in **USD** (the settlement asset is USDC). Enforcement is
SDK-agnostic: the buyer quotes first (an unpaid 402 read), checks the mandate,
and only then pays.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class PaymentDeclined(Exception):
    """Raised when a payment is refused — by the mandate, or by the rails."""


@dataclass
class SpendingPolicy:
    """The limits an operator sets. ``None`` means unlimited for that dimension."""

    max_per_payment_usd: float | None = None
    daily_cap_usd: float | None = None
    # Lowercased recipient addresses the agent may pay. Empty => any recipient.
    allowed_sellers: list[str] = field(default_factory=list)
    # Unix timestamp after which the mandate stops authorizing anything.
    expires_at: float | None = None
    # Human-readable purpose ("dinner reservations only, this week") — shown
    # wherever the mandate is granted or displayed; advisory, not enforced.
    intent: str | None = None


@dataclass
class Mandate:
    """A policy plus the running spend it enforces against."""

    policy: SpendingPolicy
    spent_usd: float = 0.0

    def check(self, *, price_usd: float, pay_to: str) -> str | None:
        """Return a human-readable denial reason, or ``None`` if the payment is
        allowed. Called with the quoted price before the buyer signs."""
        p = self.policy
        if p.expires_at is not None and time.time() > p.expires_at:
            return "mandate expired"
        if p.max_per_payment_usd is not None and price_usd > p.max_per_payment_usd:
            return (f"${price_usd:g} exceeds max per payment "
                    f"${p.max_per_payment_usd:g}")
        if p.allowed_sellers and pay_to.lower() not in p.allowed_sellers:
            return "recipient not on the seller allowlist"
        if p.daily_cap_usd is not None and self.spent_usd + price_usd > p.daily_cap_usd:
            remaining = max(p.daily_cap_usd - self.spent_usd, 0)
            return f"would exceed daily cap (remaining ${remaining:g})"
        return None

    def record(self, price_usd: float) -> None:
        self.spent_usd += price_usd
