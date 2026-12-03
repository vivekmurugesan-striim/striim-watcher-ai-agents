"""Thin, provider-agnostic wrapper around litellm.

Every agent calls the same :meth:`ModelRouter.complete` regardless of which
provider it's pointed at — the provider/model/key live in the ``ProviderConfig``
passed in, which the API layer resolves from ``ai_providers`` (Settings → AI
Providers) at call time. Keeping this wrapper thin (rather than hand-rolling a
client per provider) is what makes "swap the model for this agent" a config
change, not a code change.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import litellm

from modelrouter.types import ProviderConfig, ProviderKind

#: litellm model-string prefix per provider kind, e.g. "anthropic/claude-sonnet-5-5".
_LITELLM_PREFIX: dict[ProviderKind, str] = {
    ProviderKind.ANTHROPIC: "anthropic",
    ProviderKind.OPENAI: "openai",
    ProviderKind.GOOGLE: "gemini",
    ProviderKind.AZURE_OPENAI: "azure",
    ProviderKind.OLLAMA: "ollama",
}


logger = logging.getLogger(__name__)

#: Back-off before each retry of a rate-limited or temporarily unavailable
#: completion. Reasoning agents make several calls a minute, which free-tier
#: quotas (e.g. Gemini's 15 requests/minute) routinely trip, and providers
#: answer 503 "overloaded" in bursts; waiting it out beats failing the run.
RATE_LIMIT_BACKOFF_SECONDS = (10.0, 30.0, 60.0)
_RETRY_DELAY = re.compile(r"retry(?:Delay)?\D{0,20}?(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def _retry_after(exc: Exception, default: float) -> float:
    """The provider's own suggested wait, when its error message carries one."""
    match = _RETRY_DELAY.search(str(exc))
    return min(float(match.group(1)) + 1, 90.0) if match else default


class BudgetExceededError(RuntimeError):
    """Raised when a completion's actual cost exceeds the caller's per-run budget.

    The caller (an agent run) should catch this, abort the run, and file a
    "budget exceeded" finding instead of letting the run silently overspend.
    """


@dataclass
class ToolCall:
    id: str
    name: str
    #: Parsed JSON arguments; ``{}`` when the model sent something unparseable
    #: (``arguments_error`` then says why, so the caller can tell the model).
    arguments: dict[str, Any]
    arguments_error: str | None = None


@dataclass
class CompletionResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    raw: Any = None
    tool_calls: list[ToolCall] = field(default_factory=list)

    def assistant_message(self) -> dict[str, Any]:
        """This reply in OpenAI chat format, to append to the conversation
        before the matching ``role: tool`` results."""
        message: dict[str, Any] = {"role": "assistant", "content": self.content or None}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in self.tool_calls
            ]
        return message


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _parse_tool_calls(message: Any) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for i, raw in enumerate(_get(message, "tool_calls") or []):
        function = _get(raw, "function")
        name = _get(function, "name") or ""
        raw_args = _get(function, "arguments")
        arguments: dict[str, Any] = {}
        error = None
        if isinstance(raw_args, dict):
            arguments = raw_args
        elif raw_args:
            try:
                parsed = json.loads(raw_args)
                if isinstance(parsed, dict):
                    arguments = parsed
                else:
                    error = "arguments must be a JSON object"
            except json.JSONDecodeError as exc:
                error = f"arguments were not valid JSON: {exc}"
        calls.append(ToolCall(id=_get(raw, "id") or f"call_{i}", name=name, arguments=arguments,
                              arguments_error=error))
    return calls


class ModelRouter:
    """One instance per agent run (or follow-up question): ``budget_usd`` caps
    the *total* spend across every completion made through it, which is what
    matters once an agent makes several calls in a tool-calling loop."""

    def __init__(self, provider: ProviderConfig, *, budget_usd: float | None = None) -> None:
        self.provider = provider
        self.budget_usd = budget_usd
        self.spent_usd = 0.0
        self.tokens_used = 0

    def _model_string(self, model: str | None) -> str:
        prefix = _LITELLM_PREFIX[self.provider.kind]
        name = model or self.provider.default_model
        return name if "/" in name else f"{prefix}/{name}"

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
        max_tokens: int = 1024,
    ) -> CompletionResult:
        if self.budget_usd is not None and self.spent_usd >= self.budget_usd:
            raise BudgetExceededError(
                f"run budget ${self.budget_usd:.4f} already spent (${self.spent_usd:.4f})"
            )
        extra: dict[str, Any] = {}
        if tools and tool_choice is not None:
            extra["tool_choice"] = tool_choice
        for attempt in range(len(RATE_LIMIT_BACKOFF_SECONDS) + 1):
            try:
                response = await litellm.acompletion(
                    model=self._model_string(model),
                    messages=messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    api_key=self.provider.api_key,
                    api_base=self.provider.base_url,
                    **extra,
                )
                break
            except (litellm.RateLimitError, litellm.ServiceUnavailableError) as exc:
                if attempt == len(RATE_LIMIT_BACKOFF_SECONDS):
                    raise
                delay = _retry_after(exc, RATE_LIMIT_BACKOFF_SECONDS[attempt])
                logger.info(
                    "%s from %s; retrying in %.0fs", type(exc).__name__, self.provider.kind, delay
                )
                await asyncio.sleep(delay)

        usage = response.get("usage", {}) if isinstance(response, dict) else response.usage
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or usage.get("prompt_tokens", 0)
        completion_tokens = getattr(usage, "completion_tokens", 0) or usage.get("completion_tokens", 0)
        try:
            cost_usd = litellm.completion_cost(completion_response=response)
        except Exception:  # noqa: BLE001 - cost is best-effort; an unpriced/unknown
            # model should never fail the completion itself, just report $0 cost.
            cost_usd = 0.0

        self.spent_usd += cost_usd or 0.0
        self.tokens_used += (prompt_tokens or 0) + (completion_tokens or 0)
        if self.budget_usd is not None and self.spent_usd > self.budget_usd:
            raise BudgetExceededError(
                f"run cost ${self.spent_usd:.4f} exceeds run budget ${self.budget_usd:.4f}"
            )

        message = response["choices"][0]["message"] if isinstance(response, dict) \
            else response.choices[0].message

        return CompletionResult(
            content=_get(message, "content") or "",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            raw=response,
            tool_calls=_parse_tool_calls(message),
        )
