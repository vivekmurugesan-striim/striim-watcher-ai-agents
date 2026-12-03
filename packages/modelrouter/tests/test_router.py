"""ModelRouter behaviour that doesn't need a real provider: tool-call
parsing, cumulative budgets, and rate-limit retries (litellm is patched)."""

from __future__ import annotations

from typing import Any

import litellm
import pytest

from modelrouter import router as router_module
from modelrouter.router import BudgetExceededError, ModelRouter
from modelrouter.types import ProviderConfig, ProviderKind

pytestmark = pytest.mark.asyncio

PROVIDER = ProviderConfig(id="p", kind=ProviderKind.GOOGLE, name="g", default_model="gemini-x", api_key="k")


def _response(content: str | None = "hi", tool_calls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": content, "tool_calls": tool_calls}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


@pytest.fixture
def fake_litellm(monkeypatch: pytest.MonkeyPatch):
    state: dict[str, Any] = {"responses": [], "calls": [], "cost": 0.01, "sleeps": []}

    async def acompletion(**kwargs: Any) -> Any:
        state["calls"].append(kwargs)
        item = state["responses"].pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def no_sleep(seconds: float) -> None:
        state["sleeps"].append(seconds)

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda completion_response: state["cost"])
    monkeypatch.setattr(router_module.asyncio, "sleep", no_sleep)
    return state


async def test_tool_calls_are_parsed_and_round_trip(fake_litellm):
    fake_litellm["responses"] = [
        _response(None, [
            {"id": "c1", "function": {"name": "run_sql", "arguments": '{"sql": "SELECT 1"}'}},
            {"id": "c2", "function": {"name": "run_sql", "arguments": "{not json"}},
        ])
    ]
    result = await ModelRouter(PROVIDER).complete([{"role": "user", "content": "x"}], tools=[{}], tool_choice="auto")
    good, bad = result.tool_calls
    assert (good.name, good.arguments, good.arguments_error) == ("run_sql", {"sql": "SELECT 1"}, None)
    assert bad.arguments == {} and "not valid JSON" in (bad.arguments_error or "")
    message = result.assistant_message()
    assert message["tool_calls"][0]["function"] == {"name": "run_sql", "arguments": '{"sql": "SELECT 1"}'}
    assert fake_litellm["calls"][0]["tool_choice"] == "auto"
    assert fake_litellm["calls"][0]["model"] == "gemini/gemini-x"


async def test_budget_is_cumulative_across_calls(fake_litellm):
    fake_litellm["responses"] = [_response(), _response(), _response()]
    fake_litellm["cost"] = 0.04
    router = ModelRouter(PROVIDER, budget_usd=0.1)
    await router.complete([{"role": "user", "content": "1"}])
    await router.complete([{"role": "user", "content": "2"}])
    assert (router.tokens_used, round(router.spent_usd, 2)) == (30, 0.08)
    with pytest.raises(BudgetExceededError):
        await router.complete([{"role": "user", "content": "3"}])  # 0.12 > 0.10
    with pytest.raises(BudgetExceededError):
        await router.complete([{"role": "user", "content": "4"}])  # refused before calling
    assert len(fake_litellm["calls"]) == 3


def _rate_limited(message: str = "quota exceeded") -> Exception:
    return litellm.RateLimitError(message=message, llm_provider="gemini", model="gemini-x")


async def test_rate_limits_are_retried_using_the_providers_suggested_delay(fake_litellm):
    fake_litellm["responses"] = [_rate_limited('"retryDelay": "55s"'), _rate_limited(), _response("ok")]
    result = await ModelRouter(PROVIDER).complete([{"role": "user", "content": "x"}])
    assert result.content == "ok"
    assert fake_litellm["sleeps"] == [56.0, 30.0]


async def test_temporary_unavailability_is_retried(fake_litellm):
    overloaded = litellm.ServiceUnavailableError(message="overloaded", llm_provider="gemini", model="gemini-x")
    fake_litellm["responses"] = [overloaded, _response("ok")]
    assert (await ModelRouter(PROVIDER).complete([{"role": "user", "content": "x"}])).content == "ok"
    assert fake_litellm["sleeps"] == [10.0]


async def test_rate_limits_give_up_eventually(fake_litellm):
    fake_litellm["responses"] = [_rate_limited() for _ in range(4)]
    with pytest.raises(litellm.RateLimitError):
        await ModelRouter(PROVIDER).complete([{"role": "user", "content": "x"}])
    assert len(fake_litellm["calls"]) == 4
