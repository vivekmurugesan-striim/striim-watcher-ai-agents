"""Watches Striim applications as data pipelines: are they running, is data
moving through them, how far behind is the target.

Mirrors the semantics of StriimWatcher's own alert functions
(``get_terminated_app_alerts``, ``get_backpressure_alerts``,
``get_high_lee_alerts``, ``get_striimwatcher_silence_alerts``) but reads the
raw ``striim_mon_*`` tables directly instead of calling them: those functions
only fire for apps listed in the optional ``ApplicationAlertThresholds``
setup table, and a deployment that never filled it in would get nothing.
Thresholds here are defaults overridable per deployment via ``params``.

Windows are anchored on the newest ``batchdate`` in each table, not this
server's clock (see ``deterministic.latest_batchdate``). Only apps present in
StriimWatcher's most recent poll are evaluated, so an app that was undeployed
an hour ago doesn't keep reporting its last state.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import mean
from typing import Any

from sw_agents.base import AgentContext, BaseAgent, Finding, ParamDoc, Severity
from sw_agents.deterministic import (
    Check,
    Detection,
    group_rows,
    latest_batchdate,
    run_checks,
    summarize_detections,
    trailing_run,
)
from sw_agents.parsing import as_utc, sql_timestamp, to_float

#: StriimWatcher's own definition of a problem state; COMPLETED, STOPPED,
#: CREATED and DEPLOYED are legitimate non-running states, not failures.
_DEFAULT_PROBLEM_STATUSES = ("HALT", "CRASH", "UNKNOWN")

_DIFF_COLUMNS = ("diffNumOfInserts", "diffNumOfUpdates", "diffNumOfDeletes", "diffNumOfPkupdates")


def _minutes_between(start: Any, end: Any) -> float:
    a, b = as_utc(start), as_utc(end)
    if a is None or b is None:
        return 0.0
    return (b - a).total_seconds() / 60


def _status(row: dict[str, Any]) -> str:
    return str(row.get("appstatus") or "").strip().upper()


def _positive_sum(column: str) -> str:
    # A negative diff means the target is ahead (catching up a backlog) and
    # isn't an error, so it must not cancel out another table's real gap.
    return f"SUM(CASE WHEN {column} > 0 THEN {column} ELSE 0 END)"


class ReplicationPipelineAgent(BaseAgent):
    key = "replication-pipeline"
    name = "Replication Pipeline Agent"
    category = "pipelines"
    default_schedule_cron = "*/5 * * * *"

    description = (
        "Watches every Striim application as a data pipeline: is it running, is data moving "
        "through it, and how far behind is the target."
    )
    how_it_works = (
        ("Flags StriimWatcher itself when its newest poll is older than silence_threshold_minutes "
        "— every other finding is only as fresh as that poll."),
        ("For each app in StriimWatcher's latest poll: alerts when it has stayed in a problem "
        "status (HALT, CRASH, UNKNOWN by default) for terminated_threshold_minutes, when it has "
        "been backpressured for backpressure_threshold_minutes, or when input keeps arriving but "
        "output hasn't moved for stalled_output_threshold_minutes."),
        ("Checks end-to-end latency (LEE) per source→target path against the warning and critical "
        "minutes."),
        ("For running apps with recovery on, flags checkpoints that haven't advanced in "
        "checkpoint_stale_minutes."),
        ("Flags apps whose target keeps falling further behind the source "
        "(striim_mon_table_comparison)."),
        ("Windows are anchored on the newest batchdate, not the server clock; checks whose table "
        "is missing are skipped."),
    )
    reads_tables = (
        "striim_mon_appdetail",
        "striim_mon_lee",
        "striim_mon_checkpoint_history",
        "striim_mon_table_comparison",
    )
    ai_usage = (
        "Detection is pure SQL and thresholds — the model never decides what is wrong. One batched "
        "call rewrites the run's detections as a plain-English summary and recommended action; if "
        "that call fails, the finding keeps the factual text the check produced."
    )
    parameters = (
        ParamDoc("lookback_minutes", 60, "History each app-status check looks at."),
        ParamDoc("silence_threshold_minutes", 30, "Age of StriimWatcher's newest poll that counts as silent."),
        ParamDoc("problem_statuses", ["HALT", "CRASH", "UNKNOWN"], "App statuses treated as not running."),
        ParamDoc("terminated_threshold_minutes", 10, "How long an app must stay in a problem status."),
        ParamDoc("backpressure_threshold_minutes", 15, "How long an app must stay backpressured."),
        ParamDoc("stalled_output_threshold_minutes", 30, "How long output may stand still while input grows."),
        ParamDoc("lee_lookback_minutes", 30, "Window of latency samples considered."),
        ParamDoc("lee_warning_minutes", 5, "End-to-end latency that raises a warning."),
        ParamDoc("lee_critical_minutes", 15, "End-to-end latency that is critical."),
        ParamDoc("checkpoint_stale_minutes", 60, "Checkpoint age that counts as not advancing."),
        ParamDoc("checkpoint_history_days", 7, "How far back to look for an app's last checkpoint."),
        ParamDoc("divergence_lookback_minutes", 60, "Window for the source/target comparison."),
        ParamDoc("divergence_min_events", 1000, "Pending events before a widening gap is flagged."),
    )

    async def run(self, ctx: AgentContext) -> list[Finding]:
        checks = [
            Check("app-status", ("striim_mon_appdetail",), lambda: self._app_status(ctx)),
            Check("end-to-end-latency", ("striim_mon_lee",), lambda: self._latency(ctx)),
            Check(
                "checkpoint-progress",
                ("striim_mon_appdetail", "striim_mon_checkpoint_history"),
                lambda: self._checkpoints(ctx),
            ),
            Check(
                "source-target-divergence",
                ("striim_mon_table_comparison",),
                lambda: self._divergence(ctx),
            ),
        ]
        return await summarize_detections(ctx.model_router, await run_checks(ctx.data_source, checks))

    async def _app_status(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        lookback = params.get("lookback_minutes", 60)
        terminated_min = params.get("terminated_threshold_minutes", 10)
        problem_statuses = {s.upper() for s in params.get("problem_statuses", _DEFAULT_PROBLEM_STATUSES)}
        backpressure_min = params.get("backpressure_threshold_minutes", 15)
        stall_min = params.get("stalled_output_threshold_minutes", 30)
        silence_min = params.get("silence_threshold_minutes", 30)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_appdetail")
        if latest is None:
            return []

        detections: list[Detection] = []
        silent_for = _minutes_between(latest, datetime.now(UTC))
        if silent_for >= silence_min:
            detections.append(
                Detection(
                    severity=Severity.CRITICAL,
                    entity_type="striimwatcher",
                    entity_name="striimwatcher",
                    title="StriimWatcher has stopped reporting",
                    raw_description=(
                        f"The newest application data StriimWatcher wrote is {silent_for:.0f} minutes old. "
                        "Every other pipeline finding reflects the deployment as of that poll, not now."
                    ),
                    evidence={"latest_batchdate": latest, "minutes_since": round(silent_for)},
                )
            )

        window = max(lookback, terminated_min, backpressure_min, stall_min)
        cutoff = sql_timestamp(latest - timedelta(minutes=window))
        result = await ctx.data_source.run_query(
            "SELECT appName AS appname, appStatus AS appstatus, isBackpressured AS isbackpressured, "
            "totalInput AS totalinput, totalOutput AS totaloutput, deploymentOn AS deploymenton, "
            "batchdate AS batchdate "
            "FROM striim_mon_appdetail "
            f"WHERE batchdate >= '{cutoff}' "
            "ORDER BY appName, batchdate"
        )

        for (app,), rows in group_rows(result.rows, "appname").items():
            last = rows[-1]
            if last["batchdate"] != latest:
                continue  # not in StriimWatcher's latest poll: undeployed or no longer reported
            status = _status(last)
            base_evidence = {"app_name": app, "status": status, "deployment_on": last.get("deploymenton")}

            if status in problem_statuses:
                spell = trailing_run(rows, lambda r: _status(r) in problem_statuses)
                duration = _minutes_between(spell[0]["batchdate"], latest)
                if duration >= terminated_min:
                    detections.append(
                        Detection(
                            severity=Severity.CRITICAL,
                            entity_type="application",
                            entity_name=app,
                            title=f"{app}: application not running",
                            raw_description=(
                                f"Application {app} has been in {status} state for at least "
                                f"{duration:.0f} minutes (threshold {terminated_min} minutes)."
                            ),
                            evidence={**base_evidence, "problem_minutes": round(duration)},
                        )
                    )
                continue

            backpressured = trailing_run(rows, lambda r: r.get("isbackpressured") is True)
            if backpressured:
                duration = _minutes_between(backpressured[0]["batchdate"], latest)
                if duration >= backpressure_min:
                    detections.append(
                        Detection(
                            severity=Severity.WARNING,
                            entity_type="application",
                            entity_name=app,
                            title=f"{app}: sustained backpressure",
                            raw_description=(
                                f"Application {app} has been backpressured for at least {duration:.0f} "
                                f"minutes ({len(backpressured)} consecutive polls) — a downstream component "
                                "can't keep up, so events are queuing."
                            ),
                            evidence={**base_evidence, "backpressured_minutes": round(duration)},
                        )
                    )

            if status == "RUNNING":
                detections.extend(self._stalled_output(app, rows, latest, stall_min, base_evidence))

        return detections

    @staticmethod
    def _stalled_output(
        app: str, rows: list[dict[str, Any]], latest: datetime, stall_min: float, base_evidence: dict[str, Any]
    ) -> list[Detection]:
        latest_output = to_float(rows[-1].get("totaloutput"))
        if latest_output is None:
            return []
        flat = trailing_run(
            rows, lambda r: _status(r) == "RUNNING" and to_float(r.get("totaloutput")) == latest_output
        )
        duration = _minutes_between(flat[0]["batchdate"], latest)
        if len(flat) < 2 or duration < stall_min:
            return []
        input_start, input_end = to_float(flat[0].get("totalinput")), to_float(rows[-1].get("totalinput"))
        if input_start is None or input_end is None or input_end <= input_start:
            return []  # nothing arriving either: an idle source, not a stuck pipeline
        return [
            Detection(
                severity=Severity.WARNING,
                entity_type="application",
                entity_name=app,
                title=f"{app}: output stalled while input keeps arriving",
                raw_description=(
                    f"Application {app} is RUNNING and received {input_end - input_start:,.0f} new input "
                    f"events over the last {duration:.0f} minutes, but its total output hasn't moved from "
                    f"{latest_output:,.0f} in that time."
                ),
                evidence={
                    **base_evidence,
                    "stalled_minutes": round(duration),
                    "input_delta": input_end - input_start,
                    "total_output": latest_output,
                },
            )
        ]

    async def _latency(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        warning_min = params.get("lee_warning_minutes", 5)
        critical_min = params.get("lee_critical_minutes", 15)
        lookback = params.get("lee_lookback_minutes", 30)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_lee")
        if latest is None:
            return []
        cutoff = sql_timestamp(latest - timedelta(minutes=lookback))
        result = await ctx.data_source.run_query(
            "SELECT sourceApp AS sourceapp, sourceName AS sourcename, sourceType AS sourcetype, "
            "targetApp AS targetapp, targetName AS targetname, targetType AS targettype, "
            "avgLEE AS avglee, maxLEE AS maxlee, batchdate AS batchdate "
            "FROM striim_mon_lee "
            f"WHERE batchdate >= '{cutoff}' "
            "ORDER BY sourceApp, sourceName, targetApp, targetName, batchdate"
        )

        detections: list[Detection] = []
        paths = group_rows(result.rows, "sourceapp", "sourcename", "targetapp", "targetname")
        for (source_app, source, target_app, target), rows in paths.items():
            if rows[-1]["batchdate"] != latest:
                continue
            # StriimWatcher's get_high_lee_alerts treats avgLEE as milliseconds.
            series = [v / 60_000 for v in (to_float(r.get("avglee")) for r in rows) if v is not None]
            if not series or series[-1] < warning_min:
                continue
            window_avg = mean(series)
            if window_avg < warning_min:
                continue  # a single spike, not sustained
            severity = Severity.CRITICAL if window_avg >= critical_min else Severity.WARNING
            threshold = critical_min if severity == Severity.CRITICAL else warning_min
            max_lee = max((v for v in (to_float(r.get("maxlee")) for r in rows) if v is not None), default=None)
            path = f"{source} → {target}"
            detections.append(
                Detection(
                    severity=severity,
                    entity_type="pipeline",
                    entity_name=path,
                    title=f"{path}: high end-to-end latency",
                    raw_description=(
                        f"End-to-end latency from {source} ({source_app}) to {target} ({target_app}) "
                        f"averaged {window_avg:.1f} minutes over the last {lookback} minutes and is "
                        f"{series[-1]:.1f} minutes now, above the {threshold} minute threshold."
                    ),
                    evidence={
                        "app_name": source_app,
                        "target_app": target_app,
                        "source_type": rows[-1].get("sourcetype"),
                        "target_type": rows[-1].get("targettype"),
                        "latest_lee_minutes": round(series[-1], 2),
                        "window_avg_lee_minutes": round(window_avg, 2),
                        "window_max_lee_minutes": round(max_lee / 60_000, 2) if max_lee is not None else None,
                        "samples": len(series),
                    },
                )
            )
        return detections

    async def _checkpoints(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        stale_min = params.get("checkpoint_stale_minutes", 60)
        history_days = params.get("checkpoint_history_days", 7)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_appdetail")
        if latest is None:
            return []
        app_rows = await ctx.data_source.run_query(
            "SELECT appName AS appname, appStatus AS appstatus, isRecoveryEnabled AS isrecoveryenabled, "
            "totalInput AS totalinput, batchdate AS batchdate "
            "FROM striim_mon_appdetail "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=stale_min))}' "
            "ORDER BY appName, batchdate"
        )
        history = await ctx.data_source.run_query(
            "SELECT appName AS appname, MAX(batchdate) AS last_checkpoint "
            "FROM striim_mon_checkpoint_history "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(days=history_days))}' "
            "GROUP BY appName"
        )
        last_checkpoint = {r["appname"]: r["last_checkpoint"] for r in history.rows}

        detections: list[Detection] = []
        for (app,), rows in group_rows(app_rows.rows, "appname").items():
            last = rows[-1]
            if last["batchdate"] != latest or _status(last) != "RUNNING" or last.get("isrecoveryenabled") is not True:
                continue
            if app not in last_checkpoint:
                continue  # never seen a checkpoint for it: history collection may simply be off for this app
            age = _minutes_between(last_checkpoint[app], latest)
            input_start, input_end = to_float(rows[0].get("totalinput")), to_float(last.get("totalinput"))
            data_flowing = input_start is not None and input_end is not None and input_end > input_start
            if age < stale_min or not data_flowing:
                continue  # an idle app has no new positions to checkpoint
            detections.append(
                Detection(
                    severity=Severity.WARNING,
                    entity_type="application",
                    entity_name=app,
                    title=f"{app}: checkpoints not advancing",
                    raw_description=(
                        f"Application {app} is RUNNING with recovery enabled and still receiving data, but "
                        f"StriimWatcher hasn't recorded a new checkpoint for it in {age:.0f} minutes. A restart "
                        "now would have to replay everything since the last checkpoint."
                    ),
                    evidence={
                        "app_name": app,
                        "last_checkpoint_batchdate": last_checkpoint[app],
                        "minutes_since_checkpoint": round(age),
                    },
                )
            )
        return detections

    async def _divergence(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        min_events = params.get("divergence_min_events", 1000)
        lookback = params.get("divergence_lookback_minutes", 60)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_table_comparison")
        if latest is None:
            return []
        pending = " + ".join(_positive_sum(c) for c in _DIFF_COLUMNS)
        result = await ctx.data_source.run_query(
            f"SELECT appName AS appname, batchdate AS batchdate, {pending} AS pending_events "
            "FROM striim_mon_table_comparison "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "GROUP BY appName, batchdate "
            "ORDER BY appName, batchdate"
        )

        flagged: dict[str, tuple[float, float, int]] = {}
        for (app,), rows in group_rows(result.rows, "appname").items():
            if rows[-1]["batchdate"] != latest or len(rows) < 2:
                continue
            first, last = to_float(rows[0]["pending_events"]) or 0.0, to_float(rows[-1]["pending_events"]) or 0.0
            if last >= min_events and last > first:
                flagged[app] = (first, last, len(rows))
        if not flagged:
            return []

        per_table = " + ".join(f"CASE WHEN {c} > 0 THEN {c} ELSE 0 END" for c in _DIFF_COLUMNS)
        tables = await ctx.data_source.run_query(
            f"SELECT appName AS appname, sourceName AS sourcename, targetName AS targetname, "
            f"{per_table} AS pending_events "
            "FROM striim_mon_table_comparison "
            f"WHERE batchdate >= '{sql_timestamp(latest)}' "
            "ORDER BY pending_events DESC",
            row_limit=500,
        )
        top_tables: dict[str, list[dict[str, Any]]] = {}
        for row in tables.rows:
            app_tables = top_tables.setdefault(row["appname"], [])
            if len(app_tables) < 5 and (to_float(row["pending_events"]) or 0) > 0:
                app_tables.append(
                    {"source": row["sourcename"], "target": row["targetname"], "pending": row["pending_events"]}
                )

        return [
            Detection(
                severity=Severity.WARNING,
                entity_type="application",
                entity_name=app,
                title=f"{app}: target falling behind source",
                raw_description=(
                    f"Application {app}'s target is {last:,.0f} change events behind its source, up from "
                    f"{first:,.0f} {lookback} minutes ago — the gap is growing, not closing."
                ),
                evidence={
                    "app_name": app,
                    "pending_events": last,
                    "pending_events_at_window_start": first,
                    "lookback_minutes": lookback,
                    "top_tables": top_tables.get(app, []),
                },
            )
            for app, (first, last, _samples) in flagged.items()
        ]
