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


class FindingKind(StrEnum):
    #: A condition that is true *now*: re-detected each run while it lasts,
    #: auto-resolved once a successful run no longer sees it.
    ALERT = "alert"
    #: An analysis (a correlation, a pattern over days). Not re-checked each
    #: run, so it stays open until a person resolves it.
    INSIGHT = "insight"


@dataclass
class Finding:
    severity: Severity
    entity_type: str  # e.g. "application", "node", "connector"
    entity_name: str
    title: str
    summary: str
    recommended_action: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)  # e.g. {"sql": ..., "rows": [...]}
    kind: FindingKind = FindingKind.ALERT


@dataclass
class OpenFinding:
    """A still-open finding from the app DB, handed to agents that reason
    across other agents' results (the Correlator, Log Triage)."""

    agent_key: str
    severity: str
    kind: str
    entity_type: str
    entity_name: str
    title: str
    summary: str
    recommended_action: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int = 1
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentContext:
    """Everything an agent run needs, assembled by the orchestrator before ``run()``."""

    data_source: DataSourceAdapter
    model_router: ModelRouter
    params: dict[str, Any] = field(default_factory=dict)
    triggered_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: Every agent's open findings (this agent's own included) at the time of this run.
    open_findings: list[OpenFinding] = field(default_factory=list)
    #: Why this run happened: "schedule", "manual", or "findings" (dispatched
    #: because new findings appeared — see ``BaseAgent.trigger_on_new_findings``).
    trigger: str = "schedule"


@dataclass(frozen=True)
class ParamDoc:
    """One tunable key an agent reads from ``agents.params``, for the UI and docs."""

    name: str
    default: Any
    description: str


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
    #: Also dispatch this agent, outside its schedule, when another agent
    #: opens a new alert while at least ``trigger_min_open_alerts`` alerts are
    #: open — rate-limited to once per ``trigger_cooldown_minutes``.
    trigger_on_new_findings: bool = False
    trigger_min_open_alerts: int = 2
    trigger_cooldown_minutes: int = 60

    # What the Agents screen shows when an agent is opened. Keep these in
    # step with ``run`` — tests check that every key read from ``ctx.params``
    # is documented in ``parameters``.
    #: One sentence: what the agent watches for.
    description: str = ""
    #: What a single run does, step by step.
    how_it_works: tuple[str, ...] = ()
    #: The StriimWatcher tables it reads.
    reads_tables: tuple[str, ...] = ()
    #: How it uses the AI provider (and what happens without one).
    ai_usage: str = ""
    #: Every key it reads from ``ctx.params``, with its default.
    parameters: tuple[ParamDoc, ...] = ()

    @abstractmethod
    async def run(self, ctx: AgentContext) -> list[Finding]:
        """Execute one pass and return the findings it produced (may be empty)."""
