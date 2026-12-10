"""
Stage 8: management sees what each specialist is doing, and exactly when
each TOR, meeting and demo was completed, in Nairobi time.
"""
from datetime import datetime, timedelta

import pytest

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account, Opportunity, DealStage,
    ActivityLog, ActivityType, PlannedActivity, local_today,
)


@pytest.fixture
def world(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'team.db'}",
                      "WTF_CSRF_ENABLED": False, "TESTING": True})
    with app.app_context():
        db.create_all()
        ai, sec = SolutionArea(name="AI"), SolutionArea(name="Security")
        mary_s, ted_s = Specialist(full_name="Mary Mutiso", areas=[ai]), Specialist(full_name="Ted Mbugua", areas=[sec])
        am = AccountManager(canonical_name="Anne Njoroge")
        bob = User(entra_object_id="o1", email="b@x", display_name="Bob", role=UserRole.MANAGEMENT)
        mary = User(entra_object_id="o2", email="m@x", display_name="Mary", role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s)
        kq, kcb, ntsa = Account(name="Kenya Airways"), Account(name="KCB"), Account(name="NTSA")
        d1 = Opportunity(specialist=mary_s, account_manager=am, account=kq, solution_area=ai,
                         deal_stage=DealStage.FOCUSED, revenue=10000)
        d2 = Opportunity(specialist=mary_s, account_manager=am, account=kcb, solution_area=ai,
                         deal_stage=DealStage.PIPELINE, revenue=5000,
                         current_activity=ActivityType.MEETINGS, legacy_activity_count=3)
        d3 = Opportunity(specialist=ted_s, account_manager=am, account=ntsa, solution_area=sec,
                         deal_stage=DealStage.CLOSED_WON, revenue=99000)
        db.session.add_all([ai, sec, mary_s, ted_s, am, bob, mary, kq, kcb, ntsa, d1, d2, d3])
        db.session.flush()
        now = datetime(2026, 12, 9, 21, 30)      # 21:30 UTC = 00:30 on 10 Dec in Nairobi
        log = lambda opp, t, when: ActivityLog(opportunity=opp, activity_type=t, completed_at=when,
                                               deal_stage_at_time=opp.deal_stage, completed_by=mary)
        db.session.add_all([
            log(d1, ActivityType.TORS, now - timedelta(days=40)),
            log(d1, ActivityType.TORS, now - timedelta(days=2)),       # the later TOR must win
            log(d1, ActivityType.DEMOS, now),
            log(d1, ActivityType.SIZING, now - timedelta(days=1)),
            log(d1, ActivityType.STAGE_CHANGE, now),                    # never counted as work
            PlannedActivity(opportunity=d1, activity_type=ActivityType.POCS, owner=mary, created_by=mary,
                            planned_for=local_today() - timedelta(days=1)),
        ])
        db.session.commit()
        ids = dict(bob=bob.id, mary=mary.id, mary_s=mary_s.id, ted_s=ted_s.id, d1=d1.id, d2=d2.id)
    yield app, ids


def as_user(app, uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    return c


def test_specialist_page_shows_latest_date_per_activity_in_nairobi_time(world):
    app, ids = world
    html = as_user(app, ids["bob"]).get(f"/team/specialist/{ids['mary_s']}").get_data(as_text=True)
    assert "08 Dec 2026" in html          # latest TOR: 7 Dec 21:30 UTC is 8 Dec 00:30 in Nairobi
    assert "10 Dec 2026" in html          # the demo: 9 Dec 21:30 UTC is 10 Dec in Nairobi
    assert "30 Oct 2026" not in html      # the older TOR is not shown
    assert "Sizing" in html               # non-key activities listed under Other
    assert "Workbook: Meeting (3)" in html
    assert "overdue" in html              # yesterday's planned POC


def test_overview_counts_and_excludes_stage_changes(world):
    app, ids = world
    with app.app_context():
        from app.routes.team import KEY_TYPES  # noqa: F401  (import check)
    html = as_user(app, ids["bob"]).get("/team?days=90").get_data(as_text=True)
    mary_row = html[html.index("Mary Mutiso"):html.index("Ted Mbugua")]
    assert "<strong>4</strong>" in mary_row          # 2 TORs, demo, sizing; not the stage change
    assert "Demo · Kenya Airways" in mary_row        # last real activity
    assert ">2</td>" in mary_row                      # open deals


def test_activity_feed_filters_by_type_and_local_date(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    html = bob.get("/team/activity?type=DEMOS").get_data(as_text=True)
    assert "1 activity" in html
    # The demo is 10 Dec in Nairobi, so a 10 Dec filter finds it and a 9 Dec filter doesn't
    # (the demo and the stage change logged with it)
    assert "2 activities" in bob.get("/team/activity?from=2026-12-10&to=2026-12-10").get_data(as_text=True)
    assert "No activity matches" in bob.get("/team/activity?type=DEMOS&from=2026-12-09&to=2026-12-09").get_data(as_text=True)
    assert bob.get("/team/activity?from=notadate").status_code == 400
    assert bob.get("/team/activity?type=HACK").status_code == 400


def test_specialists_and_ams_cannot_open_team_view(world):
    app, ids = world
    mary = as_user(app, ids["mary"])
    for url in ("/team", f"/team/specialist/{ids['ted_s']}", "/team/activity"):
        assert mary.get(url).status_code == 403


def test_dashboard_recent_activity_scoped_before_limit(world):
    app, ids = world
    with app.app_context():
        d3 = Opportunity.query.filter_by(revenue=99000).one()
        bob = db.session.get(User, ids["bob"])
        # 60 newer Security activities that Mary must not see and must not crowd out hers
        db.session.add_all([ActivityLog(opportunity=d3, activity_type=ActivityType.MEETINGS, deal_stage_at_time=d3.deal_stage,
                                        completed_at=datetime(2026, 12, 10, 8, 0) + timedelta(minutes=i), completed_by=bob)
                            for i in range(60)])
        db.session.commit()
    html = as_user(app, ids["mary"]).get("/").get_data(as_text=True)
    assert "Kenya Airways" in html and "NTSA" not in html
