"""Agent registry and spending mandates for the console (on the x402 SDK).

Each agent has its own wallet and a **USD** spending ``Mandate`` (from
``apps.buyer.mandate``) — the mandate the operator grants it. The buyer enforces
that mandate *before* it signs anything, so an over-limit or off-allowlist
request is refused and never becomes a signature. State is in-memory (fine for a
demo).
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field

from eth_account import Account
from eth_account.signers.local import LocalAccount

from apps.buyer import Mandate, SpendingPolicy


@dataclass
class ActivityEvent:
    seq: int
    ts: float
    actor: str  # "buyer" | "seller" | "facilitator" | "policy" | "system" | "agent"
    text: str

    def to_json(self) -> dict:
        return {"seq": self.seq, "ts": self.ts, "actor": self.actor, "text": self.text}


@dataclass
class Agent:
    id: str
    name: str
    account: LocalAccount
    mandate: Mandate
    activity: list[ActivityEvent] = field(default_factory=list)
    # Serializes one agent's payments so the mandate check + spend record can't
    # interleave across threads and overshoot the daily cap.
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
        p = self.mandate.policy
        return {
            "id": self.id,
            "name": self.name,
            "address": self.address,
            "policy": {
                "max_per_payment_usd": p.max_per_payment_usd,
                "daily_cap_usd": p.daily_cap_usd,
                "allowed_sellers": p.allowed_sellers,
            },
            "spent_usd": self.mandate.spent_usd,
            "activity": [e.to_json() for e in self.activity],
        }


def default_mandate() -> Mandate:
    return Mandate(SpendingPolicy(max_per_payment_usd=25, daily_cap_usd=50))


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
                          mandate=default_mandate())
            agent.log("system", f"agent registered — wallet {account.address}")
            self._agents[agent_id] = agent
            return agent

    def get(self, agent_id: str) -> Agent | None:
        with self._lock:
            return self._agents.get(agent_id)

    def list(self) -> list[Agent]:
        with self._lock:
            return list(self._agents.values())
