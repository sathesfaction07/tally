"""What Tally asks of BigQuery, checked without a project. With one, set TALLY_BIGQUERY_PROJECT
and the questions and access tests run there as well (see conftest.py)."""

from types import SimpleNamespace

import pytest

from tally.access import load_user
from tally.desk import Desk
from tally.semantic import query

bq = pytest.importorskip("tally.bigquery")
from google.api_core.exceptions import BadRequest  # noqa: E402


class Client:
    """Stands in for Google's client and keeps what it was sent."""

    def __init__(self, project, location):
        self.sent, self.fail = [], False

    def query(self, sql, job_config):
        self.sent.append((sql, job_config))
        if self.fail:
            raise BadRequest("bytes billed limit exceeded")
        rows = type("Rows", (list,), {"schema": [SimpleNamespace(name="value")]})
        return SimpleNamespace(result=lambda: rows([SimpleNamespace(values=lambda: (42,))]))


@pytest.fixture
def warehouse(monkeypatch):
    monkeypatch.setattr(bq.bigquery, "Client", Client)
    return bq.BigQuery("a-project")


def test_a_question_is_sent_as_bigquery_sql_with_a_limit_on_what_it_reads(warehouse):
    a = query(warehouse, load_user("elena"), "net_revenue", "2025-01")
    assert a.rows == [{"value": 42}]
    ((sql, config),) = warehouse.client.sent
    assert sql == a.sql and "DATE(o.ordered_at, 'America/New_York')" in sql
    assert "region IN ('East')" in sql
    assert config.maximum_bytes_billed == bq.MAX_BYTES
    assert str(config.default_dataset) == "a-project.tally"


def test_a_query_bigquery_refuses_is_an_error_the_agent_can_read(warehouse):
    warehouse.client.fail = True
    said = Desk(warehouse, load_user("ada"), "?").run_sql("SELECT COUNT(*) FROM orders")
    assert "bytes billed limit exceeded" in said["error"]
