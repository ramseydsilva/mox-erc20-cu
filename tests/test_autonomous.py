"""Tests for the autonomous Claude-driven buyer loop.

These drive `web.autonomous.run_goal` with a fake Anthropic client (a scripted
sequence of tool-use responses), so they exercise the full loop — tool
dispatch, result feedback, and termination — with no API key and no network.
"""

import json
from types import SimpleNamespace

from web.autonomous import MODEL, run_goal


def _text(t):
    return SimpleNamespace(type="text", text=t)


def _thinking(t):
    return SimpleNamespace(type="thinking", thinking=t)


def _tool(name, inp, id):
    return SimpleNamespace(type="tool_use", name=name, input=inp, id=id)


def _response(content, stop_reason):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class FakeClient:
    """Returns a scripted list of responses and records the create() calls."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


def _harness():
    events = []
    bought = []

    def services_fn():
        return {"services": [{"resource": "/insight", "price_snek": 10}]}

    def status_fn():
        return {"balance_snek": 100, "mandate": {"max_per_payment_snek": 25}}

    def buy_fn(resource, params=None):
        bought.append((resource, params or {}))
        return {"status": "settled", "paid_snek": 10, "resource": {"report": "ok"}}

    def log(actor, text):
        events.append((actor, text))

    return events, bought, services_fn, status_fn, buy_fn, log


def test_loop_lists_checks_buys_and_finishes():
    events, bought, services_fn, status_fn, buy_fn, log = _harness()
    client = FakeClient([
        _response(
            [_thinking("I should see what's on offer and what I can afford."),
             _tool("list_services", {}, "t1"),
             _tool("get_status", {}, "t2")],
            stop_reason="tool_use",
        ),
        _response(
            [_text("The insight costs 10 SNEK, within my 25 cap. Buying it."),
             _tool("buy", {"resource": "/insight"}, "t3")],
            stop_reason="tool_use",
        ),
        _response(
            [_tool("done", {"summary": "Bought the market insight for 10 SNEK."}, "t4")],
            stop_reason="tool_use",
        ),
    ])

    result = run_goal(
        goal="Buy a market insight if it costs 15 SNEK or less.",
        services_fn=services_fn, status_fn=status_fn, buy_fn=buy_fn,
        log=log, client=client,
    )

    assert result["status"] == "completed"
    assert "insight" in result["summary"].lower()
    assert bought == [("/insight", {})]
    # Uses Opus 4.8 with adaptive thinking + the tool set.
    assert client.calls[0]["model"] == MODEL
    assert client.calls[0]["thinking"]["type"] == "adaptive"
    assert {t["name"] for t in client.calls[0]["tools"]} == {
        "list_services", "get_status", "buy", "done"
    }
    # Reasoning and the goal are surfaced to the activity feed.
    actors = {a for a, _ in events}
    assert "agent" in actors


def test_loop_feeds_tool_results_back_to_the_model():
    events, bought, services_fn, status_fn, buy_fn, log = _harness()
    client = FakeClient([
        _response([_tool("list_services", {}, "t1")], stop_reason="tool_use"),
        _response([_tool("done", {"summary": "Nothing affordable."}, "t2")],
                  stop_reason="tool_use"),
    ])

    run_goal(goal="g", services_fn=services_fn, status_fn=status_fn,
             buy_fn=buy_fn, log=log, client=client)

    # The second create() call must include the tool_result for t1.
    second_messages = client.calls[1]["messages"]
    tool_results = [
        c for m in second_messages if isinstance(m.get("content"), list)
        for c in m["content"] if isinstance(c, dict) and c.get("type") == "tool_result"
    ]
    assert any(r["tool_use_id"] == "t1" for r in tool_results)
    assert json.loads(tool_results[0]["content"])["services"][0]["resource"] == "/insight"


def test_loop_stops_on_end_turn_without_done():
    events, bought, services_fn, status_fn, buy_fn, log = _harness()
    client = FakeClient([
        _response([_text("I can't find anything that fits the goal.")],
                  stop_reason="end_turn"),
    ])

    result = run_goal(goal="g", services_fn=services_fn, status_fn=status_fn,
                      buy_fn=buy_fn, log=log, client=client)

    assert result["status"] == "stopped"
    assert bought == []
