"""
Stage 5: the app refuses unsafe production settings, reports its health,
and builds https:// links behind Azure's front end.
"""
import pytest

from app import create_app
from app.models import db

GOOD = {
    "IS_PRODUCTION": True,
    "DEV_LOGIN_ENABLED": False,
    "SECRET_KEY": "x" * 48,
    "SQLALCHEMY_DATABASE_URI": "postgresql://u:p@northstar-pg.postgres.database.azure.com:5432/northstar?sslmode=require",
    "SESSION_COOKIE_SECURE": True,
}


@pytest.mark.parametrize("override, message", [
    ({"SECRET_KEY": "dev-only-change-me"}, "SECRET_KEY"),
    ({"SECRET_KEY": "short"}, "SECRET_KEY"),
    ({"SQLALCHEMY_DATABASE_URI": "sqlite:///x.db"}, "DATABASE_URL"),
    ({"SQLALCHEMY_DATABASE_URI": "postgresql://northstar:northstar@localhost:5432/northstar"}, "DATABASE_URL"),
    ({"SESSION_COOKIE_SECURE": False}, "SESSION_COOKIE_SECURE"),
])
def test_unsafe_production_settings_refuse_to_start(override, message):
    with pytest.raises(RuntimeError, match=message):
        create_app({**GOOD, **override})


def test_safe_production_settings_start():
    assert create_app(GOOD) is not None


def test_https_links_behind_azure_front_end():
    app = create_app(GOOD)
    app.add_url_rule("/where", "where", lambda: __import__("flask").url_for("auth.callback", _external=True))
    resp = app.test_client().get("/where", headers={
        "X-Forwarded-Proto": "https", "X-Forwarded-Host": "northstar-web-abc123.azurewebsites.net",
        "X-Forwarded-For": "41.90.0.1"})
    assert resp.data.decode() == "https://northstar-web-abc123.azurewebsites.net/auth/callback"


def test_healthz_reports_ok_without_signing_in(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'h.db'}"})
    resp = app.test_client().get("/healthz")
    assert resp.status_code == 200 and resp.get_json() == {"status": "ok"}


def test_healthz_reports_database_down():
    app = create_app({"SQLALCHEMY_DATABASE_URI": "postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=1"})
    assert app.test_client().get("/healthz").status_code == 503
