"""
Stage 9: the Power BI reporting views, on real Postgres.

Skipped unless REPORTING_TEST_DATABASE_URL points at a migrated Postgres
database (CI sets it). Checks that:
  - reporting.user_deal_access gives every user exactly the deals the app
    shows them (so Power BI row-level security matches the app),
  - the powerbi_reader login can read reporting views and nothing else.
"""
import os

import psycopg2
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account, Opportunity, DealStage,
    ActivityLog, ActivityType,
)
from app.rbac import scoped_opportunities

URL = os.environ.get("REPORTING_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not (URL and URL.startswith("postgresql")),
                                reason="needs a migrated Postgres (REPORTING_TEST_DATABASE_URL)")
TABLES = "activity_log, field_change, planned_activity, task, opportunity, app_user, specialist_solution_area, " \
         "specialist, solution_area, account_manager, account, target_stream"


@pytest.fixture
def app():
    app = create_app({"SQLALCHEMY_DATABASE_URI": URL, "TESTING": True})
    with app.app_context():
        db.session.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        db.session.commit()
        yield app
        db.session.rollback()
        db.session.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        db.session.commit()


def seed():
    ai, ft, sec = SolutionArea(name="AI"), SolutionArea(name="FastTrack"), SolutionArea(name="Security")
    mary_s = Specialist(full_name="Mary Mutiso", areas=[ai, ft])
    ted_s = Specialist(full_name="Ted Mbugua", areas=[sec])
    anne, james = AccountManager(canonical_name="Anne Njoroge"), AccountManager(canonical_name="James Warui")
    acct = Account(name="KCB")
    deals = [Opportunity(specialist=s, account_manager=am, account=acct, solution_area=a, deal_stage=DealStage.PIPELINE,
                         revenue=1000)
             for s, a, am in [(mary_s, ai, anne), (mary_s, ft, james), (ted_s, sec, anne), (ted_s, sec, None)]]
    users = [
        User(entra_object_id="1", email="Bob@crag", display_name="Bob", role=UserRole.MANAGEMENT),
        User(entra_object_id="2", email="mary@crag", display_name="Mary", role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s),
        User(entra_object_id="3", email="ted@crag", display_name="Ted", role=UserRole.SOLUTION_SPECIALIST, specialist=ted_s),
        User(entra_object_id="4", email="anne@crag", display_name="Anne", role=UserRole.ACCOUNT_MANAGER, account_manager=anne),
        User(entra_object_id="5", email="new@crag", display_name="New", role=UserRole.PENDING),
        User(entra_object_id="6", email="gone@crag", display_name="Gone", role=UserRole.MANAGEMENT, is_active=False),
    ]
    db.session.add_all([*deals, *users]); db.session.flush()
    db.session.add(ActivityLog(opportunity=deals[0], activity_type=ActivityType.TORS, completed_by=users[1],
                               deal_stage_at_time=DealStage.PIPELINE))
    db.session.commit()
    return users


def test_power_bi_access_matches_the_app(app):
    users = seed()
    rows = db.session.execute(text("SELECT email, deal_id FROM reporting.user_deal_access")).all()
    from_view = {}
    for email, deal_id in rows:
        from_view.setdefault(email, set()).add(deal_id)
    for u in users:
        expected = {o.id for o in scoped_opportunities(u)} if u.is_active else set()
        assert from_view.get(u.email.lower(), set()) == expected, u.display_name


def test_views_use_labels_and_names(app):
    seed()
    act = db.session.execute(text("SELECT activity, is_work, logged_by FROM reporting.activity")).one()
    assert tuple(act) == ("TOR", True, "Mary")
    deal = db.session.execute(text("SELECT account_manager, deal_stage, is_open FROM reporting.deal ORDER BY deal_id DESC LIMIT 1")).one()
    assert tuple(deal) == ("Unassigned", "Pipeline", True)


def test_reader_login_reads_reporting_only(app, monkeypatch):
    seed()
    monkeypatch.setenv("POWERBI_READER_PASSWORD", "test-only-password-123")
    result = app.test_cli_runner().invoke(args=["reporting-reader"])
    assert result.exit_code == 0, result.output
    url = make_url(URL)
    conn = psycopg2.connect(host=url.host, port=url.port, dbname=url.database,
                            user="powerbi_reader", password="test-only-password-123")
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM reporting.deal")
        assert cur.fetchone()[0] == 4
        conn.rollback()
        for stmt in ["SELECT * FROM opportunity", "SELECT * FROM app_user", "CREATE TABLE reporting.x (i int)"]:
            with pytest.raises(psycopg2.Error):
                cur.execute(stmt)
            conn.rollback()
    finally:
        conn.close()
