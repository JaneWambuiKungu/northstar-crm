"""Stage 11: fictional training data, safe for screenshots and rehearsals."""
import pytest

from app import create_app
from app.models import db, Account, Opportunity, Specialist, Task, User, ActivityLog

REAL_NAMES = ["Mary", "Ted", "Mutiso", "Mbugua", "KCB", "Equity", "Safaricom", "Kenya Airways", "CRAG"]


def make_app(tmp_path, dev=True):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'demo.db'}", "TESTING": True,
                      "DEV_LOGIN_ENABLED": dev})
    with app.app_context():
        db.create_all()
    return app


def test_demo_data_is_fictional_and_complete(tmp_path, monkeypatch):
    monkeypatch.setenv("DEV_LOGIN_ENABLED", "true")
    app = make_app(tmp_path)
    result = app.test_cli_runner().invoke(args=["demo-data"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        assert Opportunity.query.count() == 34 and ActivityLog.query.count() > 20 and Task.query.count() == 7
        names = [a.name for a in Account.query] + [s.full_name for s in Specialist.query] + \
                [u.display_name for u in User.query] + [o.description or "" for o in Opportunity.query]
        for real in REAL_NAMES:
            assert not any(real.lower() in n.lower() for n in names), real
    again = app.test_cli_runner().invoke(args=["demo-data"])
    assert again.exit_code != 0 and "already has deals" in again.output


def test_demo_data_not_available_without_dev_login(tmp_path, monkeypatch):
    monkeypatch.setenv("DEV_LOGIN_ENABLED", "false")
    app = make_app(tmp_path, dev=False)
    result = app.test_cli_runner().invoke(args=["demo-data"])
    assert result.exit_code != 0
