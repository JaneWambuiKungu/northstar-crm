"""Stage 10: security headers, friendly errors, session timeout, no inline scripts."""
import pathlib
import re
from datetime import timedelta

import pytest

from app import create_app
from app.models import db, User, UserRole

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"


@pytest.fixture
def client(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'sec.db'}", "TESTING": True})
    with app.app_context():
        db.create_all()
        u = User(entra_object_id="o", email="b@x", display_name="Bob", role=UserRole.MANAGEMENT)
        db.session.add(u); db.session.commit()
        uid = u.id
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    return app, c


def test_every_page_sends_security_headers(client):
    app, c = client
    resp = c.get("/")
    h = resp.headers
    assert "script-src 'self'" in h["Content-Security-Policy"] and "unsafe-inline" not in h["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "same-origin" and h["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" not in h          # only in production, over HTTPS


def test_hsts_in_production(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p.db'}", "TESTING": True})
    app.config["IS_PRODUCTION"] = True
    resp = app.test_client().get("/healthz")
    assert resp.headers["Strict-Transport-Security"].startswith("max-age=31536000")


def test_friendly_error_pages_without_details(client):
    app, c = client
    resp = c.get("/no-such-page")
    assert resp.status_code == 404 and "Not found" in resp.get_data(as_text=True)
    assert "Traceback" not in resp.get_data(as_text=True)


def test_session_expires_after_8_idle_hours(client):
    app, _ = client
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(hours=8)


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.html")), ids=lambda p: str(p.relative_to(TEMPLATES)))
def test_templates_have_no_inline_script_or_style(path):
    html = path.read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "inline <script> blocked by CSP"
    assert not re.search(r"\son[a-z]+\s*=", html), "inline event handler blocked by CSP"
    assert not re.search(r"\sstyle\s*=", html), "inline style blocked by CSP"
