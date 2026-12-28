import os

import pytest

from tally import oracle, warehouse


@pytest.fixture(scope="session")
def rows():
    return warehouse.generate()


@pytest.fixture(scope="session")
def duck(rows):
    return warehouse.connect(rows)


@pytest.fixture(scope="session", params=["duckdb", "bigquery"])
def con(request):
    """Both warehouses. BigQuery needs a project loaded with `python -m tally.bigquery load`."""
    if request.param == "duckdb":
        return request.getfixturevalue("duck")
    project = os.environ.get("TALLY_BIGQUERY_PROJECT")
    if not project:
        pytest.skip("TALLY_BIGQUERY_PROJECT is not set")
    from tally.bigquery import BigQuery

    return BigQuery(project)


@pytest.fixture(scope="session")
def facts(rows):
    return oracle.sales(rows)
