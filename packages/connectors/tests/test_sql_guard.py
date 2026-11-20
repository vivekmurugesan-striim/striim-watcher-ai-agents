import pytest

from connectors.sql_guard import GuardedSqlError, validate_select_only


def test_allows_plain_select_on_allowlisted_table():
    validate_select_only("SELECT appName, cpurate FROM mon.striim_mon_node_applications")


def test_allows_cte_and_alert_function_call():
    validate_select_only(
        "WITH recent AS (SELECT * FROM `striim_watcher_metadata`.striim_mon_appdetail) "
        "SELECT * FROM recent, `striim_watcher_metadata`.generate_unified_alerts(60)",
        dialect="bigquery",
    )


def test_rejects_non_allowlisted_table():
    with pytest.raises(GuardedSqlError, match="outside the allowlist"):
        validate_select_only("SELECT * FROM information_schema.tables")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM mon.striim_mon_appdetail WHERE appName = 'x'",
        "UPDATE mon.striim_mon_appdetail SET appStatus = 'RUNNING'",
        "DROP TABLE mon.striim_mon_appdetail",
        "INSERT INTO mon.striim_mon_appdetail (appName) VALUES ('x')",
    ],
)
def test_rejects_write_statements(sql):
    with pytest.raises(GuardedSqlError):
        validate_select_only(sql)


def test_rejects_multiple_statements():
    with pytest.raises(GuardedSqlError, match="exactly one statement"):
        validate_select_only(
            "SELECT * FROM mon.striim_mon_appdetail; SELECT * FROM mon.striim_mon_lee"
        )
