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
    # Console-custodied agents hold a key; **external** agents (e.g. an MCP
    # buyer on someone's laptop) are registered by address only — the console
    # governs their mandate but never sees their key.
    account: LocalAccount | None
    mandate: Mandate
    external_address: str | None = None
    activity: list[ActivityEvent] = field(default_factory=list)
    # Serializes one agent's payments so the mandate check + spend record can't
    # interleave across threads and overshoot the daily cap.
    payment_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1))

    @property
    def address(self) -> str:
        return self.account.address if self.account else self.external_address

    @property
    def external(self) -> bool:
        return self.account is None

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
            "external": self.external,
            "policy": {
                "max_per_payment_usd": p.max_per_payment_usd,
                "daily_cap_usd": p.daily_cap_usd,
                "allowed_sellers": p.allowed_sellers,
                "expires_at": p.expires_at,
                "intent": p.intent,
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

    def register_external(self, name: str, address: str) -> Agent:
        """Register an agent that keeps its own key (e.g. an MCP buyer): the
        console holds only the address, the mandate, and the audit trail."""
        with self._lock:
            if self._by_address_locked(address) is not None:
                raise ValueError(f"an agent with address {address} already exists")
            agent_id = f"agent-{next(self._ids)}"
            agent = Agent(id=agent_id, name=name or agent_id, account=None,
                          external_address=address, mandate=default_mandate())
            agent.log("system", f"external agent registered — wallet {address} "
                                "(keys held by the agent, mandate governed here)")
            self._agents[agent_id] = agent
            return agent

    def get(self, agent_id: str) -> Agent | None:
        with self._lock:
            return self._agents.get(agent_id)

    def get_by_address(self, address: str) -> Agent | None:
        with self._lock:
            return self._by_address_locked(address)

    def _by_address_locked(self, address: str) -> Agent | None:
        return next((a for a in self._agents.values()
                     if a.address.lower() == address.lower()), None)

    def revoke(self, agent_id: str) -> Agent | None:
        with self._lock:
            return self._agents.pop(agent_id, None)

    def list(self) -> list[Agent]:
        with self._lock:
            return list(self._agents.values())
