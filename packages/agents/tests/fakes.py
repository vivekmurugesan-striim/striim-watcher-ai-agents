"""A minimal ModelRouter double for agent tests — no real LLM call, no API
key, no network. Exercises the real ``summarize_detections`` parsing logic
against a controlled response instead of mocking that function away too."""

from __future__ import annotations

from typing import Any

from modelrouter.router import CompletionResult, ToolCall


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


class ScriptedModelRouter:
    """Plays back a fixed sequence of model replies. Each step is either a
    string (a plain-text reply) or a list of ``(tool_name, arguments)`` tool
    calls; a callable step receives the messages so far and returns one of
    those. Records every request so tests can inspect what the model saw."""

    def __init__(self, steps: list[Any], raise_error: Exception | None = None):
        self.steps = list(steps)
        self.raise_error = raise_error
        self.requests: list[dict[str, Any]] = []
        self.tokens_used = 0
        self.spent_usd = 0.0

    async def complete(self, messages, *, model=None, tools=None, tool_choice=None, max_tokens=1024):
        self.requests.append(
            {"messages": [dict(m) for m in messages], "tools": tools, "tool_choice": tool_choice}
        )
        if self.raise_error is not None:
            raise self.raise_error
        if not self.steps:
            raise AssertionError("ScriptedModelRouter ran out of scripted replies")
        step = self.steps.pop(0)
        if callable(step):
            step = step(messages)
        if isinstance(step, str):
            return CompletionResult(content=step, prompt_tokens=0, completion_tokens=0, cost_usd=0.0)
        calls = [
            ToolCall(id=f"call_{len(self.requests)}_{i}", name=name, arguments=args)
            for i, (name, args) in enumerate(step)
        ]
        return CompletionResult(content="", prompt_tokens=0, completion_tokens=0, cost_usd=0.0, tool_calls=calls)

    def tool_outputs(self, request_index: int) -> list[str]:
        """The tool results the model was shown in a given request."""
        return [m["content"] for m in self.requests[request_index]["messages"] if m.get("role") == "tool"]
