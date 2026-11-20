import pytest

from connectors.config_validation import InvalidDataSourceConfigError, validate_data_source_config
from connectors.types import DataSourceKind


def test_valid_bigquery_config_passes():
    validate_data_source_config(
        DataSourceKind.BIGQUERY, {"project_id": "my-project-123", "dataset": "striim_watcher_metadata"}
    )


def test_rejects_a_project_display_name():
    with pytest.raises(InvalidDataSourceConfigError, match="project .name."):
        validate_data_source_config(
            DataSourceKind.BIGQUERY, {"project_id": "StriimFieldProject", "dataset": "Vivek"}
        )


@pytest.mark.parametrize(
    "project_id",
    [
        "ab",  # too short
        "has_underscore",  # underscores aren't allowed
        "-leading-hyphen",
        "trailing-hyphen-",
        "1starts-with-digit",
    ],
)
def test_rejects_malformed_project_ids(project_id: str):
    with pytest.raises(InvalidDataSourceConfigError):
        validate_data_source_config(DataSourceKind.BIGQUERY, {"project_id": project_id, "dataset": "x"})


def test_rejects_missing_bigquery_dataset():
    with pytest.raises(InvalidDataSourceConfigError, match="dataset"):
        validate_data_source_config(DataSourceKind.BIGQUERY, {"project_id": "my-project-123"})


def test_valid_postgres_config_passes():
    validate_data_source_config(
        DataSourceKind.POSTGRES,
        {"host": "appdb", "port": 5432, "database": "sw_app", "user": "sw", "schema": "mon"},
    )


@pytest.mark.parametrize("port", [0, 70000, "5432", True])
def test_rejects_invalid_postgres_port(port):
    with pytest.raises(InvalidDataSourceConfigError, match="port"):
        validate_data_source_config(
            DataSourceKind.POSTGRES,
            {"host": "appdb", "port": port, "database": "sw_app", "user": "sw", "schema": "mon"},
        )


def test_rejects_missing_postgres_fields():
    with pytest.raises(InvalidDataSourceConfigError):
        validate_data_source_config(DataSourceKind.POSTGRES, {"host": "appdb", "port": 5432})
