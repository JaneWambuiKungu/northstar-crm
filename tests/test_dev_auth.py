"""
The local sign-in page must never be reachable in production. These tests
prove the three safety rules described in app/dev_auth.py.
"""
import pytest

from app import create_app
from app.models import db, User, UserRole


def _make_app(monkeypatch, tmp_path, *, dev_login, env):
    monkeypatch.setenv("DEV_LOGIN_ENABLED", "true" if dev_login else "false")
    monkeypatch.setenv("FLASK_ENV", env)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'dev.db'}")
    import importlib, app.config as cfg
    importlib.reload(cfg)  # config reads env vars at import time
    import app as app_pkg
    importlib.reload(app_pkg)
    return app_pkg.create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'dev.db'}",
                               "WTF_CSRF_ENABLED": False})


def test_refuses_to_start_in_production_with_dev_login(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError):
        _make_app(monkeypatch, tmp_path, dev_login=True, env="production")


def test_dev_login_route_absent_when_disabled(monkeypatch, tmp_path):
    app = _make_app(monkeypatch, tmp_path, dev_login=False, env="development")
    assert app.test_client().get("/dev/login").status_code == 404


def test_dev_login_only_accepts_local_test_users(monkeypatch, tmp_path):
    app = _make_app(monkeypatch, tmp_path, dev_login=True, env="development")
    with app.app_context():
        db.create_all()
        real = User(entra_object_id="real-entra-oid", email="bob@crag",
                    display_name="Bob", role=UserRole.MANAGEMENT)
        local = User(entra_object_id="dev-local-management", email="m@dev.local",
                     display_name="Test", role=UserRole.MANAGEMENT)
        db.session.add_all([real, local]); db.session.commit()
        real_id, local_id = real.id, local.id
    client = app.test_client()
    assert client.post("/dev/login", data={"user_id": real_id}).status_code == 400
    assert client.post("/dev/login", data={"user_id": local_id}).status_code == 302
