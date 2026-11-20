"""A minimal ModelRouter double for agent tests — no real LLM call, no API
key, no network. Exercises the real ``summarize_detections`` parsing logic
against a controlled response instead of mocking that function away too."""

from __future__ import annotations

from modelrouter.router import CompletionResult


class FakeModelRouter:
    def __init__(self, response_text: str | None = None, raise_error: Exception | None = None):
        self.response_text = response_text
        self.raise_error = raise_error
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages, *, model=None, tools=None, max_tokens=1024) -> CompletionResult:
        self.calls.append(messages)
        if self.raise_error is not None:
            raise self.raise_error
        return CompletionResult(
            content=self.response_text or "", prompt_tokens=0, completion_tokens=0, cost_usd=0.0
        )
