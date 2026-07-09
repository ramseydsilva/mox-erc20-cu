"""Agent registry and spending mandates.

This is the substance behind "registering an AI agent to perform payments": each
agent has its own wallet and a ``SpendingPolicy`` (the mandate the operator
grants). The registry enforces that mandate *before* the agent signs anything —
an over-limit or off-allowlist request is refused and never turns into a
signature.

State is in-memory, which is fine for a demo.
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field

from eth_account import Account
from eth_account.signers.local import LocalAccount

from market.types import PaymentRequirements

ONE = 10**18


@dataclass
class SpendingPolicy:
    """The mandate an operator grants an agent. Amounts are in wei."""

    max_per_payment: int
    daily_cap: int
    # Lowercased recipient addresses the agent may pay. Empty => any recipient.
    allowed_sellers: list[str] = field(default_factory=list)
    # How long a signed authorization stays valid.
    validity_seconds: int = 600

    def to_json(self) -> dict:
        return {
            "max_per_payment": self.max_per_payment,
            "daily_cap": self.daily_cap,
            "allowed_sellers": self.allowed_sellers,
            "validity_seconds": self.validity_seconds,
        }


@dataclass
class ActivityEvent:
    seq: int
    ts: float
    actor: str  # "buyer" | "seller" | "policy" | "system"
    text: str

    def to_json(self) -> dict:
        return {"seq": self.seq, "ts": self.ts, "actor": self.actor, "text": self.text}


@dataclass
class Agent:
    id: str
    name: str
    account: LocalAccount
    policy: SpendingPolicy
    spent: int = 0  # cumulative settled spend, in wei
    activity: list[ActivityEvent] = field(default_factory=list)
    last_payment_header: str | None = None  # for the replay demo
    last_payment_path: str | None = None  # resource+query the last payment was for
    # Serializes a single agent's payments so the mandate check (which reads
    # `spent`) and the subsequent `record_spend` can't interleave across
    # threads and overshoot the daily cap. Held by the /pay handler.
    payment_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1))

    @property
    def address(self) -> str:
        return self.account.address

    def log(self, actor: str, text: str) -> ActivityEvent:
        event = ActivityEvent(next(self._seq), time.time(), actor, text)
        self.activity.append(event)
        return event

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "address": self.address,
            "policy": self.policy.to_json(),
            "spent": self.spent,
            "activity": [e.to_json() for e in self.activity],
        }


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str = ""


def default_policy() -> SpendingPolicy:
    return SpendingPolicy(
        max_per_payment=25 * ONE,
        daily_cap=50 * ONE,
        allowed_sellers=[],
        validity_seconds=600,
    )


class AgentRegistry:
    def __init__(self):
        self._agents: dict[str, Agent] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def create(self, name: str) -> Agent:
        with self._lock:
            agent_id = f"agent-{next(self._ids)}"
            account = Account.create()
            agent = Agent(id=agent_id, name=name or agent_id, account=account,
                          policy=default_policy())
            agent.log("system", f"agent registered — wallet {account.address}")
            self._agents[agent_id] = agent
            return agent

    def get(self, agent_id: str) -> Agent | None:
        # Hold the lock for reads too: create() mutates _agents from another
        # thread, and iterating/reading concurrently could raise or observe a
        # partially-updated dict.
        with self._lock:
            return self._agents.get(agent_id)

    def list(self) -> list[Agent]:
        with self._lock:
            return list(self._agents.values())

    def evaluate(self, agent: Agent, requirements: PaymentRequirements) -> PolicyDecision:
        """Check a quoted payment against the agent's mandate."""
        amount = requirements.max_amount_required
        if amount > agent.policy.max_per_payment:
            return PolicyDecision(
                False,
                f"amount {_snek(amount)} exceeds max per payment "
                f"{_snek(agent.policy.max_per_payment)}",
            )
        allow = agent.policy.allowed_sellers
        if allow and requirements.pay_to.lower() not in allow:
            return PolicyDecision(False, "recipient not on the seller allowlist")
        if agent.spent + amount > agent.policy.daily_cap:
            remaining = max(agent.policy.daily_cap - agent.spent, 0)
            return PolicyDecision(
                False,
                f"would exceed daily cap (remaining {_snek(remaining)})",
            )
        return PolicyDecision(True)

    def record_spend(self, agent: Agent, amount: int) -> None:
        with self._lock:
            agent.spent += amount


def _snek(wei: int) -> str:
    return f"{wei / ONE:g} SNEK"
