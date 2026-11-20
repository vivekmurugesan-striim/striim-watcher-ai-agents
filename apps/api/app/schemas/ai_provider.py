from __future__ import annotations

from datetime import datetime

from modelrouter.types import ProviderKind
from pydantic import BaseModel, ConfigDict


class AIProviderCreate(BaseModel):
    name: str
    kind: ProviderKind
    default_model: str
    base_url: str | None = None
    #: Omit for a provider that needs none (e.g. a local Ollama instance).
    api_key: str | None = None
    is_default: bool = False


class AIProviderUpdate(BaseModel):
    name: str | None = None
    default_model: str | None = None
    base_url: str | None = None
    api_key: str | None = None  # omit to keep the existing stored key
    is_default: bool | None = None


class AIProviderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: ProviderKind
    default_model: str
    base_url: str | None
    #: e.g. "...ab12", or null if no key is configured — never the real value.
    api_key_masked: str | None
    is_default: bool
    created_at: datetime
    updated_at: datetime
