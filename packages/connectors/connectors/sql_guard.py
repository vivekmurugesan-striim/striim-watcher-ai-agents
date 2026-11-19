"""Shared guard every agent's SQL passes through before it reaches a warehouse.

Every agent — deterministic or LangGraph-driven — queries the warehouse through one
function: :func:`validate_select_only`. It never executes anything; it only decides
whether a statement is allowed to. Adapters (BigQuery, PostgreSQL, ...) call this
before running a query, so no agent can bypass it by going around the connector layer.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

#: Table/function name prefixes an agent is allowed to read. StriimWatcher's own
#: tables and alert functions live under these; nothing else is queryable.
DEFAULT_ALLOWED_PREFIXES: tuple[str, ...] = (
    "mon",  # mon.striim_mon_*, mon.* functions (PostgreSQL dialect)
    "striim_mon_",  # striim_watcher_metadata.striim_mon_* (BigQuery dialect, dataset-qualified)
    "get_",  # get_terminated_app_alerts(), get_backpressure_alerts(), ...
    "generate_unified_alerts",
    "looker_",
)

_FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Merge,
    exp.TruncateTable,
    exp.Grant,
)


class GuardedSqlError(ValueError):
    """Raised when a statement fails the read-only / allowlist guard."""


def _table_name(table: exp.Table) -> str:
    # Use only the rightmost identifier (the table/function name itself) for the
    # allowlist check — project/dataset/schema qualifiers are not part of the name.
    # A table-valued function call (e.g. `dataset.generate_unified_alerts(60)`) parses
    # with `table.this` as a Func/Anonymous node rather than a plain identifier, so
    # `table.name` alone would come back empty — fall back to the function's own name.
    if isinstance(table.this, exp.Func):
        return table.this.name.lower()
    return table.name.lower()


def validate_select_only(
    sql: str,
    *,
    allowed_prefixes: tuple[str, ...] = DEFAULT_ALLOWED_PREFIXES,
    dialect: str | None = None,
) -> exp.Expression:
    """Parse ``sql`` and raise :class:`GuardedSqlError` unless it is a single
    read-only SELECT (optionally with CTEs) that only references allowlisted
    tables/functions. Returns the parsed AST on success, so callers can also
    inject a row limit before executing it.
    """
    statements = sqlglot.parse(sql, read=dialect)
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise GuardedSqlError("exactly one statement is allowed per query")

    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.With, exp.Union, exp.Subquery)):
        raise GuardedSqlError(f"only SELECT/WITH statements are allowed, got {type(tree).__name__}")

    for forbidden_type in _FORBIDDEN_NODE_TYPES:
        if next(tree.find_all(forbidden_type), None) is not None:
            raise GuardedSqlError(f"statement contains a forbidden operation: {forbidden_type.__name__}")

    cte_aliases = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    referenced = {_table_name(t) for t in tree.find_all(exp.Table)} - cte_aliases
    disallowed = {
        name
        for name in referenced
        if not any(name.startswith(prefix) for prefix in allowed_prefixes)
    }
    if disallowed:
        raise GuardedSqlError(
            "statement references tables/functions outside the allowlist: "
            + ", ".join(sorted(disallowed))
        )

    return tree
