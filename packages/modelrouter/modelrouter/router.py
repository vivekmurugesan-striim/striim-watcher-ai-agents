"""Thin, provider-agnostic wrapper around litellm.

Every agent calls the same :meth:`ModelRouter.complete` regardless of which
provider it's pointed at — the provider/model/key live in the ``ProviderConfig``
passed in, which the API layer resolves from ``ai_providers`` (Settings → AI
Providers) at call time. Keeping this wrapper thin (rather than hand-rolling a
client per provider) is what makes "swap the model for this agent" a config
change, not a code change.
"""

from __future__ import annotations

from dataclasses import dataclass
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


class BudgetExceededError(RuntimeError):
    """Raised when a completion's actual cost exceeds the caller's per-run budget.

    The caller (an agent run) should catch this, abort the run, and file a
    "budget exceeded" finding instead of letting the run silently overspend.
    """


@dataclass
class CompletionResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    raw: Any = None


class ModelRouter:
    def __init__(self, provider: ProviderConfig, *, budget_usd: float | None = None) -> None:
        self.provider = provider
        self.budget_usd = budget_usd

    def _model_string(self, model: str | None) -> str:
        prefix = _LITELLM_PREFIX[self.provider.kind]
        name = model or self.provider.default_model
        return name if "/" in name else f"{prefix}/{name}"

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        max_tokens: int = 1024,
    ) -> CompletionResult:
        response = await litellm.acompletion(
            model=self._model_string(model),
            messages=messages,
            tools=tools,
            max_tokens=max_tokens,
            api_key=self.provider.api_key,
            api_base=self.provider.base_url,
        )

        usage = response.get("usage", {}) if isinstance(response, dict) else response.usage
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or usage.get("prompt_tokens", 0)
        completion_tokens = getattr(usage, "completion_tokens", 0) or usage.get("completion_tokens", 0)
        try:
            cost_usd = litellm.completion_cost(completion_response=response)
        except Exception:  # noqa: BLE001 - cost is best-effort; an unpriced/unknown
            # model should never fail the completion itself, just report $0 cost.
            cost_usd = 0.0

        if self.budget_usd is not None and cost_usd > self.budget_usd:
            raise BudgetExceededError(
                f"completion cost ${cost_usd:.4f} exceeds run budget ${self.budget_usd:.4f}"
            )

        content = response["choices"][0]["message"]["content"] if isinstance(response, dict) \
            else response.choices[0].message.content

        return CompletionResult(
            content=content or "",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            raw=response,
        )
