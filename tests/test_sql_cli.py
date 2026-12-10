"""The read-only `flask sql` learning tool refuses anything that could change data."""
import pytest

from app import create_app
from app.models import db, Account


@pytest.fixture
def app(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'sql.db'}", "TESTING": True})
    with app.app_context():
        db.create_all()
        db.session.add(Account(name="KCB")); db.session.commit()
    return app


@pytest.mark.parametrize("query", [
    "DELETE FROM account", "UPDATE account SET name='x'", "DROP TABLE account",
    "SELECT 1; DELETE FROM account", "EXPLAIN ANALYZE SELECT * FROM account",
    "EXPLAIN (ANALYZE) SELECT * FROM account",
])
def test_refuses_writes(app, query):
    result = app.test_cli_runner().invoke(args=["sql", query])
    assert result.exit_code != 0 and "Only a single SELECT" in result.output


@pytest.mark.parametrize("query", ["SELECT name FROM account", "EXPLAIN SELECT * FROM account",
                                   "WITH a AS (SELECT name FROM account) SELECT * FROM a"])
def test_allows_reads(app, query):
    result = app.test_cli_runner().invoke(args=["sql", query])
    assert result.exit_code == 0, result.output


def test_data_changing_cte_is_rolled_back(app):
    app.test_cli_runner().invoke(args=["sql", "WITH d AS (DELETE FROM account RETURNING id) SELECT * FROM d"])
    with app.app_context():
        assert Account.query.count() == 1
