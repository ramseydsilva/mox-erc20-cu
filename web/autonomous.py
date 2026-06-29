"""Autonomous Claude-driven buyer agent.

Given a natural-language goal and the agent's wallet + spending mandate, Claude
decides which marketplace services to buy and drives the x402 purchase flow on
its own. It runs a manual tool-use loop (Anthropic Python SDK, Claude Opus 4.8,
adaptive thinking): Claude calls `list_services` / `get_status` / `buy`, we
execute those against the existing app internals, and feed results back until it
calls `done`.

The spending mandate is still enforced on the backend before any signature (the
`buy` tool routes through the same settlement path as the REST endpoint), so the
model cannot exceed the limits the operator set no matter what it "decides".

The Anthropic client is injectable so tests can drive the loop with a fake — no
API key required in CI.
"""

from __future__ import annotations

import json
from typing import Callable, Optional

MODEL = "claude-opus-4-8"

SYSTEM_PROMPT = """\
You are an autonomous payment agent acting on behalf of your owner. You have \
your own crypto wallet funded with SNEK tokens and a spending mandate — hard \
limits your owner set (max per payment, a daily cap, and possibly an allowed \
seller list). Your job is to accomplish the owner's goal by purchasing services \
from the marketplace, paying for them yourself with signed on-chain \
authorizations.

How to operate:
- You are autonomous. The owner is not watching and cannot answer questions — \
never ask for confirmation or permission; decide and act.
- Before buying, check what's offered with `list_services` and your wallet and \
mandate with `get_status`.
- Only buy what advances the goal and fits within your mandate. The mandate is \
also enforced automatically — an over-limit purchase is refused before it is \
signed — so check the limits first to avoid wasted attempts.
- Spend frugally: don't buy more than the goal requires.
- When the goal is met, or you cannot proceed within your mandate, call `done` \
with a short summary of what you did and why.

Keep any text you write to one or two brief sentences."""

TOOLS = [
    {
        "name": "list_services",
        "description": (
            "List the marketplace services you can buy, with each service's "
            "resource path, price in SNEK, and seller address. Call this first."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_status",
        "description": (
            "Get your current SNEK balance and your spending mandate (max per "
            "payment, daily cap, amount already spent, and remaining headroom)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "buy",
        "description": (
            "Purchase / reserve a service by its resource path (e.g. \"/insight\" "
            "or \"/reserve\"). For services that need parameters — like the "
            "restaurant \"/reserve\", which takes date, time and party — pass them "
            "in `params`; the price is computed from them. Settlement happens "
            "on-chain via a signed authorization; the spending mandate is enforced "
            "before signing, so an over-limit or off-allowlist request is refused. "
            "Returns the settlement result and, on success, the delivered resource."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "resource": {
                    "type": "string",
                    "description": "The service resource path to buy.",
                },
                "params": {
                    "type": "object",
                    "description": (
                        "Parameters for the service, if any. For \"/reserve\": "
                        "date (YYYY-MM-DD), time (HH:MM, 24h), party (integer)."
                    ),
                },
            },
            "required": ["resource"],
        },
    },
    {
        "name": "done",
        "description": (
            "Call when the goal is accomplished or you cannot proceed within your "
            "mandate. Provide a short summary of what you did and why."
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
    services_fn: Callable[[], dict],
    status_fn: Callable[[], dict],
    buy_fn: Callable[[str, dict], dict],
    log: Callable[[str, str], object],
    client=None,
    max_rounds: int = 8,
) -> dict:
    """Drive the autonomous purchase loop. Returns {status, summary}."""
    if client is None:  # pragma: no cover - real client needs an API key
        import anthropic

        client = anthropic.Anthropic()

    log("agent", f"goal received — {goal}")
    messages = [{"role": "user", "content": f"Owner's goal: {goal}"}]

    for _ in range(max_rounds):
        response = client.messages.create(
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

        # Echo the full assistant turn (including thinking blocks) back unchanged.
        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result, done_summary = _dispatch(
                block.name, block.input, services_fn, status_fn, buy_fn, log
            )
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result),
                }
            )
            if done_summary is not None:
                messages.append({"role": "user", "content": tool_results})
                log("agent", f"✅ done — {done_summary}")
                return {"status": "completed", "summary": done_summary}

        messages.append({"role": "user", "content": tool_results})

    log("agent", "stopped — reached the step limit without finishing")
    return {"status": "stopped", "summary": "reached the step limit"}


def _dispatch(name, inp, services_fn, status_fn, buy_fn, log):
    """Execute one tool call. Returns (result_dict, done_summary_or_None)."""
    if name == "list_services":
        log("agent", "checking the marketplace")
        return services_fn(), None
    if name == "get_status":
        log("agent", "checking wallet balance and mandate")
        return status_fn(), None
    if name == "buy":
        inp = inp or {}
        resource = inp.get("resource", "")
        params = inp.get("params") or {}
        detail = f"{resource} {params}" if params else resource
        log("agent", f"deciding to buy {detail}")
        return buy_fn(resource, params), None
    if name == "done":
        return {"acknowledged": True}, (inp or {}).get("summary", "")
    return {"error": f"unknown tool {name}"}, None


def _last_text(response) -> Optional[str]:
    texts = [b.text for b in response.content if b.type == "text" and b.text.strip()]
    return texts[-1] if texts else None
