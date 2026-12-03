"""Watches individual source and target components (the "connectors") rather
than whole applications: is each source keeping up with its database, is
each target accepting what it's sent, and — for Oracle via OJet — is the
reader itself under memory or transaction pressure.

Connector-type usage share and per-component throughput are live statistics
rather than findings, so they're served by the API's ``/connectors/usage``
endpoint, not produced here.

Most of these tables are gated by their own StriimWatcher option (Include
Source Information, Include OJet Metrics, ...) and the OJet/Oracle ones only
have rows for Oracle sources, so any check whose table is absent is skipped.
"""

from __future__ import annotations

from datetime import timedelta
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
from sw_agents.parsing import as_utc, parse_quantity, sql_timestamp, to_float

#: (label, used column, limit column) — striim_mon_ojet_ext_metrics stores
#: these as TEXT with no documented unit, so only their ratio is relied on.
_OJET_MEMORY_POOLS = (
    ("LogMiner", "logminerused", "logminermax"),
    ("Capture", "captureused", "captureallocated"),
    ("Apply", "applyused", "applyallocated"),
    ("Streams pool", "streamsused", "streamsallocated"),
)


def _minutes_between(start: Any, end: Any) -> float:
    a, b = as_utc(start), as_utc(end)
    if a is None or b is None:
        return 0.0
    return (b - a).total_seconds() / 60


def _usage_pct(used_raw: Any, limit_raw: Any) -> float | None:
    used, limit = parse_quantity(used_raw), parse_quantity(limit_raw)
    if used is None or limit is None or used[1] != limit[1] or limit[0] <= 0:
        return None
    return used[0] / limit[0] * 100


class ConnectorUsageAgent(BaseAgent):
    key = "connector-usage"
    name = "Connector Usage Agent"
    category = "connectors"
    default_schedule_cron = "0 * * * *"

    description = (
        "Watches individual sources and targets: is each source keeping up with its database, is "
        "each target accepting what it is sent, and is an Oracle OJet reader under memory or "
        "transaction pressure."
    )
    how_it_works = (
        ("Source read lag: flags a source whose lag stays above the warning or critical minutes "
        "for min_consecutive_samples polls, or that hasn't read new data for "
        "source_freshness_warning_minutes."),
        "Target discards: flags a target that is discarding events.",
        ("OJet memory: flags an OJet reader whose memory use stays above the warning or critical "
        "percentage for ojet_min_consecutive_samples polls."),
        "OJet spill: flags OJet transactions spilling to disk.",
        ("Oracle open transactions: flags transactions that have been open longer than the warning "
        "or critical minutes."),
        ("Most of these tables are optional StriimWatcher features, and the OJet ones only exist "
        "for Oracle sources: a check whose table is missing is skipped. Connector-type usage "
        "share is shown on the Connectors screen, not raised as findings."),
    )
    reads_tables = (
        "striim_mon_source_information",
        "striim_mon_target_information",
        "striim_mon_ojet_ext_metrics",
        "striim_mon_ojet_metrics",
        "striim_mon_oracle_open_trx",
    )
    ai_usage = (
        "Detection is pure SQL and thresholds — the model never decides what is wrong. One batched "
        "call rewrites the run's detections as a plain-English summary and recommended action; if "
        "that call fails, the finding keeps the factual text the check produced."
    )
    parameters = (
        ParamDoc("lookback_minutes", 60, "History each source/target check looks at."),
        ParamDoc("read_lag_warning_minutes", 5, "Source read lag that raises a warning."),
        ParamDoc("read_lag_critical_minutes", 30, "Source read lag that is critical."),
        ParamDoc("min_consecutive_samples", 2, "Consecutive polls a lag must persist for."),
        ParamDoc("source_freshness_warning_minutes", 240, "Minutes without new source data that is flagged."),
        ParamDoc("ojet_memory_warning_pct", 85.0, "OJet memory use % that raises a warning."),
        ParamDoc("ojet_memory_critical_pct", 95.0, "OJet memory use % that is critical."),
        ParamDoc("ojet_min_consecutive_samples", 3, "Consecutive polls OJet memory must stay high."),
        ParamDoc("open_transaction_warning_minutes", 30, "Open Oracle transaction age that raises a warning."),
        ParamDoc("open_transaction_critical_minutes", 120, "Open Oracle transaction age that is critical."),
        ParamDoc("open_transaction_lookback_minutes", 180, "Window of open-transaction samples considered."),
    )

    async def run(self, ctx: AgentContext) -> list[Finding]:
        checks = [
            Check("source-lag", ("striim_mon_source_information",), lambda: self._source_lag(ctx)),
            Check("target-discards", ("striim_mon_target_information",), lambda: self._target_discards(ctx)),
            Check("ojet-memory", ("striim_mon_ojet_ext_metrics",), lambda: self._ojet_memory(ctx)),
            Check("ojet-spill", ("striim_mon_ojet_metrics",), lambda: self._ojet_spill(ctx)),
            Check(
                "oracle-open-transactions",
                ("striim_mon_oracle_open_trx",),
                lambda: self._open_transactions(ctx),
            ),
        ]
        return await summarize_detections(ctx.model_router, await run_checks(ctx.data_source, checks))

    async def _source_lag(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        lookback = params.get("lookback_minutes", 60)
        lag_warning_min = params.get("read_lag_warning_minutes", 5)
        lag_critical_min = params.get("read_lag_critical_minutes", 30)
        min_samples = params.get("min_consecutive_samples", 2)
        freshness_warning_min = params.get("source_freshness_warning_minutes", 240)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_source_information")
        if latest is None:
            return []
        result = await ctx.data_source.run_query(
            "SELECT appName AS appname, componentName AS componentname, readLag AS readlag, "
            "sourceFreshnessMinutes AS sourcefreshnessminutes, batchdate AS batchdate "
            "FROM striim_mon_source_information "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "ORDER BY appName, componentName, batchdate"
        )

        def lag_minutes(row: dict[str, Any]) -> float | None:
            lag_ms = to_float(row.get("readlag"))  # documented as milliseconds
            return lag_ms / 60_000 if lag_ms is not None else None

        detections: list[Detection] = []
        for (app, component), rows in group_rows(result.rows, "appname", "componentname").items():
            if rows[-1]["batchdate"] != latest:
                continue
            evidence = {"app_name": app, "role": "source"}

            critical_run = trailing_run(rows, lambda r: (lag_minutes(r) or 0) >= lag_critical_min)
            warning_run = trailing_run(rows, lambda r: (lag_minutes(r) or 0) >= lag_warning_min)
            if len(critical_run) >= min_samples or len(warning_run) >= min_samples:
                is_critical = len(critical_run) >= min_samples
                current = lag_minutes(rows[-1]) or 0.0
                threshold = lag_critical_min if is_critical else lag_warning_min
                detections.append(
                    Detection(
                        severity=Severity.CRITICAL if is_critical else Severity.WARNING,
                        entity_type="source",
                        entity_name=component,
                        title=f"{component}: source read lag",
                        raw_description=(
                            f"Source {component} ({app}) is {current:.1f} minutes behind its database, at or "
                            f"above the {threshold} minute threshold for "
                            f"{len(critical_run if is_critical else warning_run)} consecutive polls."
                        ),
                        evidence={**evidence, "read_lag_minutes": round(current, 2)},
                    )
                )

            freshness = to_float(rows[-1].get("sourcefreshnessminutes"))
            if freshness is not None and freshness >= freshness_warning_min:
                detections.append(
                    Detection(
                        severity=Severity.WARNING,
                        entity_type="source",
                        entity_name=component,
                        title=f"{component}: source not reading new data",
                        raw_description=(
                            f"Source {component} ({app}) hasn't read a new event in {freshness:.0f} minutes. "
                            "That's expected for a quiet source table, but not for a busy one."
                        ),
                        evidence={**evidence, "source_freshness_minutes": freshness},
                    )
                )
        return detections

    async def _target_discards(self, ctx: AgentContext) -> list[Detection]:
        lookback = ctx.params.get("lookback_minutes", 60)
        latest = await latest_batchdate(ctx.data_source, "striim_mon_target_information")
        if latest is None:
            return []
        result = await ctx.data_source.run_query(
            "SELECT appName AS appname, componentName AS componentname, "
            "discardedEventCount AS discardedeventcount, batchdate AS batchdate "
            "FROM striim_mon_target_information "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "ORDER BY appName, componentName, batchdate"
        )

        detections: list[Detection] = []
        for (app, component), rows in group_rows(result.rows, "appname", "componentname").items():
            if rows[-1]["batchdate"] != latest or len(rows) < 2:
                continue
            first, last = to_float(rows[0].get("discardedeventcount")), to_float(rows[-1].get("discardedeventcount"))
            if first is None or last is None:
                continue
            new_discards = last - first if last >= first else last  # a drop means the counter reset
            if new_discards <= 0:
                continue
            detections.append(
                Detection(
                    severity=Severity.WARNING,
                    entity_type="target",
                    entity_name=component,
                    title=f"{component}: target discarding events",
                    raw_description=(
                        f"Target {component} ({app}) discarded {new_discards:,.0f} events in the last "
                        f"{lookback} minutes ({last:,.0f} in total). Discards usually mean events that "
                        "don't map to a target table or column."
                    ),
                    evidence={
                        "app_name": app,
                        "role": "target",
                        "new_discards": new_discards,
                        "total_discards": last,
                    },
                )
            )
        return detections

    async def _ojet_memory(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        lookback = params.get("lookback_minutes", 60)
        warning_pct = params.get("ojet_memory_warning_pct", 85.0)
        critical_pct = params.get("ojet_memory_critical_pct", 95.0)
        min_samples = params.get("ojet_min_consecutive_samples", 3)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_ojet_ext_metrics")
        if latest is None:
            return []
        pool_columns = ", ".join(f"{used} AS {used}, {limit} AS {limit}" for _, used, limit in _OJET_MEMORY_POOLS)
        result = await ctx.data_source.run_query(
            f"SELECT appname AS appname, componentname AS componentname, {pool_columns}, batchdate AS batchdate "
            "FROM striim_mon_ojet_ext_metrics "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "ORDER BY appname, componentname, batchdate"
        )

        detections: list[Detection] = []
        for (app, component), rows in group_rows(result.rows, "appname", "componentname").items():
            if rows[-1]["batchdate"] != latest:
                continue
            for label, used_col, limit_col in _OJET_MEMORY_POOLS:

                def pct(row: dict[str, Any], used_col: str = used_col, limit_col: str = limit_col) -> float:
                    return _usage_pct(row.get(used_col), row.get(limit_col)) or 0.0

                critical_run = trailing_run(rows, lambda r: pct(r) >= critical_pct)
                warning_run = trailing_run(rows, lambda r: pct(r) >= warning_pct)
                if len(warning_run) < min_samples:
                    continue
                is_critical = len(critical_run) >= min_samples
                current = pct(rows[-1])
                detections.append(
                    Detection(
                        severity=Severity.CRITICAL if is_critical else Severity.WARNING,
                        entity_type="source",
                        entity_name=component,
                        title=f"{component}: OJet {label} memory pressure",
                        raw_description=(
                            f"OJet reader {component} ({app}) is using {current:.0f}% of its allocated "
                            f"{label} memory, at or above {critical_pct if is_critical else warning_pct:.0f}% "
                            f"for {len(critical_run if is_critical else warning_run)} consecutive polls."
                        ),
                        evidence={
                            "app_name": app,
                            "role": "source",
                            "memory_pool": label,
                            "usage_pct": round(current, 1),
                            "used": rows[-1].get(used_col),
                            "limit": rows[-1].get(limit_col),
                        },
                    )
                )
        return detections

    async def _ojet_spill(self, ctx: AgentContext) -> list[Detection]:
        lookback = ctx.params.get("lookback_minutes", 60)
        min_samples = ctx.params.get("ojet_min_consecutive_samples", 3)
        latest = await latest_batchdate(ctx.data_source, "striim_mon_ojet_metrics")
        if latest is None:
            return []
        result = await ctx.data_source.run_query(
            "SELECT appname AS appname, componentname AS componentname, "
            "txnspillingtodisk AS txnspillingtodisk, batchdate AS batchdate "
            "FROM striim_mon_ojet_metrics "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "ORDER BY appname, componentname, batchdate"
        )

        detections: list[Detection] = []
        for (app, component), rows in group_rows(result.rows, "appname", "componentname").items():
            if rows[-1]["batchdate"] != latest:
                continue
            spilling = trailing_run(rows, lambda r: r.get("txnspillingtodisk") is True)
            if len(spilling) < min_samples:
                continue
            duration = _minutes_between(spilling[0]["batchdate"], latest)
            detections.append(
                Detection(
                    severity=Severity.WARNING,
                    entity_type="source",
                    entity_name=component,
                    title=f"{component}: OJet transactions spilling to disk",
                    raw_description=(
                        f"OJet reader {component} ({app}) has been spilling transactions to disk for "
                        f"{len(spilling)} consecutive polls (~{duration:.0f} minutes) — large or long-running "
                        "transactions are exceeding its in-memory capacity, which slows capture."
                    ),
                    evidence={"app_name": app, "role": "source", "spilling_minutes": round(duration)},
                )
            )
        return detections

    async def _open_transactions(self, ctx: AgentContext) -> list[Detection]:
        params = ctx.params
        warning_min = params.get("open_transaction_warning_minutes", 30)
        critical_min = params.get("open_transaction_critical_minutes", 120)
        lookback = max(params.get("open_transaction_lookback_minutes", 180), critical_min)

        latest = await latest_batchdate(ctx.data_source, "striim_mon_oracle_open_trx")
        if latest is None:
            return []
        result = await ctx.data_source.run_query(
            "SELECT appName AS appname, componentName AS componentname, transactionId AS transactionid, "
            "numOfOps AS numofops, MIN(batchdate) AS first_seen, MAX(batchdate) AS last_seen "
            "FROM striim_mon_oracle_open_trx "
            f"WHERE batchdate >= '{sql_timestamp(latest - timedelta(minutes=lookback))}' "
            "GROUP BY appName, componentName, transactionId, numOfOps"
        )

        # numOfOps can change between polls for the same transaction, which
        # splits it across rows above — fold those back into one per txn.
        transactions: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
        for row in result.rows:
            key = (row["appname"], row["componentname"], row["transactionid"])
            if None in key:
                continue
            txn = transactions.setdefault(key, {"first": row["first_seen"], "last": row["last_seen"], "ops": None})
            txn["first"] = min(txn["first"], row["first_seen"])
            txn["last"] = max(txn["last"], row["last_seen"])
            ops = to_float(row.get("numofops"))
            if ops is not None and (txn["ops"] is None or ops > txn["ops"]):
                txn["ops"] = ops

        long_running: dict[tuple[Any, Any], list[tuple[str, float, float | None]]] = {}
        for (app, component, txn_id), txn in transactions.items():
            if txn["last"] != latest:
                continue  # committed or rolled back since
            age = _minutes_between(txn["first"], latest)
            if age >= warning_min:
                long_running.setdefault((app, component), []).append((txn_id, age, txn["ops"]))

        detections: list[Detection] = []
        for (app, component), txns in long_running.items():
            txns.sort(key=lambda t: t[1], reverse=True)
            oldest_id, oldest_age, oldest_ops = txns[0]
            is_critical = oldest_age >= critical_min
            detections.append(
                Detection(
                    severity=Severity.CRITICAL if is_critical else Severity.WARNING,
                    entity_type="source",
                    entity_name=component,
                    title=f"{component}: long-running Oracle transactions",
                    raw_description=(
                        f"Oracle source {component} ({app}) has {len(txns)} transaction(s) open for at least "
                        f"{warning_min} minutes; the oldest ({oldest_id}) has been open at least "
                        f"{oldest_age:.0f} minutes"
                        + (f" with {oldest_ops:,.0f} operations" if oldest_ops is not None else "")
                        + ". Striim can't advance past an uncommitted transaction, so this holds back "
                        "the source's restart position."
                    ),
                    evidence={
                        "app_name": app,
                        "role": "source",
                        "open_transaction_count": len(txns),
                        "oldest_transaction_id": oldest_id,
                        "oldest_open_minutes": round(oldest_age),
                        "transactions": [
                            {"id": t[0], "open_minutes": round(t[1]), "ops": t[2]} for t in txns[:10]
                        ],
                    },
                )
            )
        return detections
