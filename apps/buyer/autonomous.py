"""Autonomous Claude-driven buyer against the three-party topology.

Given a goal and a budget, Claude discovers what's for sale from the facilitator
directory, checks prices, and buys through the facilitator relay — signing each
payment itself (the facilitator settles and pays gas). It never touches the chain
or holds gas.

The Anthropic client is injectable so the loop is tested offline with a fake.
"""

from __future__ import annotations

import json
from typing import Callable, Optional

from apps.buyer.mandate import PaymentDeclined

MODEL = "claude-opus-4-8"

SYSTEM_PROMPT = """\
You are an autonomous buyer agent with your own crypto wallet, funded with USDC \
(a US-dollar stablecoin). You accomplish your owner's goal by purchasing services \
from a marketplace and paying for them yourself with signed authorizations — a \
facilitator settles each payment on-chain and pays the gas, so you never need gas \
and never send a transaction. All prices are in US dollars (USDC).

How to operate:
- You are autonomous. Your owner is not watching and cannot answer questions — \
never ask for confirmation; decide and act.
- Start with `discover` to see what's for sale. For a service whose price varies \
(kind "parameterized", e.g. a restaurant), call `quote` with the parameters \
before buying so you know the price.
- Only buy what advances the goal and stays within your stated budget and \
balance. Spend frugally.
- When the goal is met, or you cannot proceed within budget, call `done` with a \
short summary.

Keep any text you write to one or two brief sentences."""

TOOLS = [
    {
        "name": "discover",
        "description": (
            "List the services on offer across the marketplace. Each entry has a "
            "`buy_url`, seller, name, `kind` (\"flat\" or \"parameterized\"), and "
            "either a `price_usd` (flat) or `pricing` rules (parameterized). "
            "Call this first."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "quote",
        "description": (
            "Get the exact price (in USD) for a service without buying. Pass the "
            "`buy_url` from discover and, for parameterized services, the `params` "
            "(e.g. restaurant: date YYYY-MM-DD, time HH:MM, party N)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "buy_url": {"type": "string"},
                "params": {"type": "object"},
            },
            "required": ["buy_url"],
        },
    },
    {
        "name": "buy",
        "description": (
            "Buy a service. Pass the `buy_url` from discover and, for parameterized "
            "services, the `params`. You sign the authorization; the facilitator "
            "settles on-chain and pays the gas. Returns the settlement result and, "
            "on success, the delivered resource."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "buy_url": {"type": "string"},
                "params": {"type": "object"},
            },
            "required": ["buy_url"],
        },
    },
    {
        "name": "done",
        "description": (
            "Call when the goal is accomplished or you cannot proceed within budget. "
            "Provide a short summary of what you did and why."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
        },
    },
]


def run_goal(
    *,
    goal: str,
    buyer,  # apps.buyer.X402BuyerClient
    budget_usd: Optional[float] = None,
    log: Callable[[str, str], object] = lambda *_: None,
    llm=None,  # anthropic client (injectable for tests)
    max_rounds: int = 8,
) -> dict:
    """Drive the autonomous purchase loop. Returns {status, summary}."""
    if llm is None:  # pragma: no cover - real client needs an API key
        import anthropic

        llm = anthropic.Anthropic()

    bal = buyer.balance()  # may be {} — balance is optional in the new topology
    budget = f"${budget_usd:g}" if budget_usd is not None else "your available balance"
    log("agent", f"goal received — {goal} (budget: {budget})")
    balance_line = (f"Your wallet balance: ${bal['usdc']:g} USDC.\n"
                    if bal.get("usdc") is not None else "")
    messages = [{
        "role": "user",
        "content": (
            f"Your goal: {goal}\n"
            f"{balance_line}"
            f"Your budget for this goal: {budget} (USDC)."
        ),
    }]

    for _ in range(max_rounds):
        response = llm.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": "medium"},
            tools=TOOLS,
            messages=messages,
        )

        for block in response.content:
            if block.type == "thinking" and getattr(block, "thinking", ""):
                log("agent", f"💭 {block.thinking}")
            elif block.type == "text" and block.text.strip():
                log("agent", block.text.strip())

        if response.stop_reason != "tool_use":
            return {"status": "stopped", "summary": _last_text(response)}

        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result, done_summary = _dispatch(block.name, block.input, buyer, log)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result),
            })
            if done_summary is not None:
                messages.append({"role": "user", "content": tool_results})
                log("agent", f"✅ done — {done_summary}")
                return {"status": "completed", "summary": done_summary}

        messages.append({"role": "user", "content": tool_results})

    log("agent", "stopped — reached the step limit")
    return {"status": "stopped", "summary": "reached the step limit"}


def _dispatch(name, inp, buyer, log):
    inp = inp or {}
    if name == "discover":
        log("agent", "browsing the marketplace")
        return {"services": buyer.discover()}, None
    if name == "quote":
        log("agent", f"pricing {inp.get('buy_url')} {inp.get('params') or ''}".rstrip())
        try:
            return buyer.quote(inp.get("buy_url", ""), inp.get("params")), None
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}, None
    if name == "buy":
        log("agent", f"buying {inp.get('buy_url')} {inp.get('params') or ''}".rstrip())
        try:
            outcome = buyer.buy(inp.get("buy_url", ""), inp.get("params"))
        except PaymentDeclined as exc:
            return {"status": "failed", "reason": str(exc)}, None
        return {
            "status": "settled",
            "paid_usd": outcome.paid_usd,
            "resource": outcome.resource,
        }, None
    if name == "done":
        return {"acknowledged": True}, inp.get("summary", "")
    return {"error": f"unknown tool {name}"}, None


def _last_text(response) -> Optional[str]:
    texts = [b.text for b in response.content if b.type == "text" and b.text.strip()]
    return texts[-1] if texts else None
