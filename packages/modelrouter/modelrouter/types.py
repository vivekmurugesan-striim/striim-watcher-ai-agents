from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class ProviderKind(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GOOGLE = "google"
    AZURE_OPENAI = "azure_openai"
    OLLAMA = "ollama"


class ProviderConfig(BaseModel):
    """One row of ``ai_providers`` — never includes the raw API key once loaded
    outside the backend process; the API layer only ever returns a masked form."""

    id: str
    kind: ProviderKind
    name: str
    default_model: str
    base_url: str | None = None
    api_key: str | None = None  # resolved from encrypted storage at call time, not stored here
