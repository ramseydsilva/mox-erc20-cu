"""Unit tests for the autonomous buyer loop (apps.buyer.autonomous.run_goal),
driven by a scripted fake Anthropic client against a fake BuyerClient — no
servers, no API key."""

from types import SimpleNamespace

from apps.buyer.autonomous import run_goal
from market import PaymentDeclined

ONE = 10**18


class FakeBuyer:
    def __init__(self, buy_result=None, buy_raises=None):
        self.bought = []
        self._buy_result = buy_result
        self._buy_raises = buy_raises

    def balance(self):
        return {"snek": 100, "eth": 0}

    def discover(self):
        return [{"buy_url": "/buy/s/insight", "name": "Insight",
                 "kind": "flat", "price_snek": 10}]

    def quote(self, buy_url, params=None):
        return {"price_snek": 10, "description": "one insight"}

    def buy(self, buy_url, params=None):
        self.bought.append((buy_url, params or {}))
        if self._buy_raises:
            raise self._buy_raises
        return self._buy_result or SimpleNamespace(
            paid_amount=10 * ONE, resource={"report": "ok"}, tx_hash="0x1",
            asset_symbol="SNEK")


def _tool(name, inp, tid):
    return SimpleNamespace(type="tool_use", name=name, input=inp, id=tid)


def _resp(content, stop_reason="tool_use"):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class FakeLLM:
    def __init__(self, script):
        self._script = list(script)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._script.pop(0)


def test_discovers_then_buys_then_done():
    buyer = FakeBuyer()
    llm = FakeLLM([
        _resp([_tool("discover", {}, "a")]),
        _resp([_tool("quote", {"buy_url": "/buy/s/insight"}, "b")]),
        _resp([_tool("buy", {"buy_url": "/buy/s/insight"}, "c")]),
        _resp([_tool("done", {"summary": "Bought the insight."}, "d")]),
    ])
    result = run_goal(goal="buy an insight", buyer=buyer, budget_snek=20, llm=llm)
    assert result["status"] == "completed"
    assert buyer.bought == [("/buy/s/insight", {})]
    # kickoff message carries the goal, balance, and budget
    kickoff = llm.calls[0]["messages"][0]["content"]
    assert "budget" in kickoff.lower() and "100" in kickoff


def test_feeds_discover_results_back():
    buyer = FakeBuyer()
    llm = FakeLLM([
        _resp([_tool("discover", {}, "a")]),
        _resp([_tool("done", {"summary": "nothing suitable"}, "b")]),
    ])
    run_goal(goal="g", buyer=buyer, llm=llm)
    import json
    tool_results = [
        c for m in llm.calls[1]["messages"] if isinstance(m.get("content"), list)
        for c in m["content"] if isinstance(c, dict) and c.get("type") == "tool_result"
    ]
    assert json.loads(tool_results[0]["content"])["services"][0]["buy_url"] == "/buy/s/insight"


def test_buy_failure_is_surfaced_not_raised():
    buyer = FakeBuyer(buy_raises=PaymentDeclined("policy: over budget"))
    llm = FakeLLM([
        _resp([_tool("buy", {"buy_url": "/buy/s/insight"}, "a")]),
        _resp([_tool("done", {"summary": "could not buy within budget"}, "b")]),
    ])
    result = run_goal(goal="g", buyer=buyer, llm=llm)
    assert result["status"] == "completed"  # loop handled the failed buy gracefully


def test_stops_on_end_turn():
    buyer = FakeBuyer()
    llm = FakeLLM([_resp([SimpleNamespace(type="text", text="can't help")],
                         stop_reason="end_turn")])
    result = run_goal(goal="g", buyer=buyer, llm=llm)
    assert result["status"] == "stopped"
    assert buyer.bought == []
