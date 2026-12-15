import pytest

from tally import oracle, warehouse


@pytest.fixture(scope="session")
def rows():
    return warehouse.generate()


@pytest.fixture(scope="session")
def con(rows):
    return warehouse.connect(rows)


@pytest.fixture(scope="session")
def facts(rows):
    return oracle.sales(rows)
