"""The plugin interface every agent implements.

Adding a sixth agent later is: one new module implementing ``BaseAgent``, one
call to ``register()``, one row in the ``agents`` table. Nothing in the API,
scheduler, or UI needs to change — they all work off the registry and the
``agents`` table, not a hardcoded list.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from connectors.base import DataSourceAdapter
from modelrouter.router import ModelRouter


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


@dataclass
class Finding:
    severity: Severity
    entity_type: str  # e.g. "application", "node", "connector"
    entity_name: str
    title: str
    summary: str
    recommended_action: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)  # e.g. {"sql": ..., "rows": [...]}


@dataclass
class AgentContext:
    """Everything an agent run needs, assembled by the orchestrator before ``run()``."""

    data_source: DataSourceAdapter
    model_router: ModelRouter
    params: dict[str, Any] = field(default_factory=dict)
    triggered_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class BaseAgent(ABC):
    #: Stable identifier — matches the ``agents.key`` column. Never renamed once shipped.
    key: str
    #: Human-readable name shown in the Agents screen.
    name: str
    #: One of the categories in the design doc: infrastructure, pipelines, connectors,
    #: deep-analysis, log-intelligence.
    category: str
    #: Default Celery Beat cron expression; overridable per-deployment from Settings.
    default_schedule_cron: str

    @abstractmethod
    async def run(self, ctx: AgentContext) -> list[Finding]:
        """Execute one pass and return the findings it produced (may be empty)."""
