"""
Stage 9: Excel export. The file holds exactly what the person may see,
keeps numbers and dates typed, shows Nairobi time, and can't carry a
formula typed into a text field.
"""
from datetime import datetime, date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account, Opportunity, DealStage,
    ActivityLog, ActivityType, Task, TargetStream,
)


@pytest.fixture
def world(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'export.db'}",
                      "WTF_CSRF_ENABLED": False, "TESTING": True})
    with app.app_context():
        db.create_all()
        ai, sec = SolutionArea(name="AI"), SolutionArea(name="Security")
        mary_s, ted_s = Specialist(full_name="Mary Mutiso", areas=[ai]), Specialist(full_name="Ted Mbugua", areas=[sec])
        am = AccountManager(canonical_name="Anne Njoroge")
        bob = User(entra_object_id="o1", email="b@x", display_name="Bob", role=UserRole.MANAGEMENT)
        mary = User(entra_object_id="o2", email="m@x", display_name="Mary", role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s)
        d1 = Opportunity(specialist=mary_s, account_manager=am, account=Account(name="Kenya Airways"), solution_area=ai,
                         deal_stage=DealStage.FOCUSED, revenue=12500.5, expected_close=date(2027, 3, 31),
                         target_stream=TargetStream(code="WP", name="Within Plan"),
                         description='=HYPERLINK("http://evil.example","click")', legacy_activity_count=2,
                         current_activity=ActivityType.SIZING)
        d2 = Opportunity(specialist=ted_s, account_manager=am, account=Account(name="NTSA"), solution_area=sec,
                         deal_stage=DealStage.PIPELINE, revenue=99000)
        db.session.add_all([bob, mary, d1, d2]); db.session.flush()
        db.session.add_all([
            ActivityLog(opportunity=d1, activity_type=ActivityType.DEMOS, completed_at=datetime(2026, 12, 9, 21, 30),
                        deal_stage_at_time=DealStage.FOCUSED, completed_by=mary, notes="+254 700 000000"),
            ActivityLog(opportunity=d2, activity_type=ActivityType.TORS, completed_at=datetime(2026, 12, 1, 9, 0),
                        deal_stage_at_time=DealStage.PIPELINE, completed_by=bob),
            Task(title="Send quote", assigned_to=mary, created_by=mary, opportunity=d1),
            Task(title="Bob secret", assigned_to=bob, created_by=bob),
        ])
        db.session.commit()
        ids = dict(bob=bob.id, mary=mary.id, ai=ai.id)
    yield app, ids


def as_user(app, uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    return c


def open_xlsx(resp):
    assert resp.status_code == 200
    assert resp.mimetype.endswith("spreadsheetml.sheet")
    assert "attachment" in resp.headers["Content-Disposition"] and resp.headers["Cache-Control"] == "no-store"
    return load_workbook(BytesIO(resp.data))


def rows(ws):
    data = list(ws.iter_rows(values_only=True))
    header = data[0]
    return [dict(zip(header, r)) for r in data[1:] if any(v is not None for v in r)]


def test_specialist_exports_only_their_deals_activities_and_tasks(world):
    app, ids = world
    wb = open_xlsx(as_user(app, ids["mary"]).get("/export/opportunities.xlsx"))
    assert wb.sheetnames == ["Opportunities", "Activities", "Tasks", "About"]
    deals = rows(wb["Opportunities"])
    assert [d["Account"] for d in deals] == ["Kenya Airways"]
    assert [a["Account"] for a in rows(wb["Activities"])] == ["Kenya Airways"]
    assert [t["Task"] for t in rows(wb["Tasks"])] == ["Send quote"]
    about = dict(r for r in wb["About"].iter_rows(values_only=True))
    assert about["What you can see"] == "Deals in your solution areas: AI"


def test_values_are_typed_and_in_nairobi_time(world):
    app, ids = world
    wb = open_xlsx(as_user(app, ids["mary"]).get("/export/opportunities.xlsx"))
    d = rows(wb["Opportunities"])[0]
    assert d["Revenue"] == 12500.5 and d["Expected Close"] == datetime(2027, 3, 31)
    assert d["Latest Demo"] == datetime(2026, 12, 10, 0, 30)      # 21:30 UTC -> 00:30 Nairobi next day
    assert d["Last activity"] == "Demo" and d["Activities logged in Northstar"] == 1
    assert d["Number of Activities (workbook)"] == 2 and d["ACTIVITY"] == "SIZING"
    assert d["Target Stream"] == "WP" and d["Link"].endswith(f"/opportunities/{d['Northstar ID']}")
    ws = wb["Opportunities"]
    revenue_col = [c.value for c in ws[1]].index("Revenue") + 1
    assert ws.cell(row=2, column=revenue_col).number_format == '"$"#,##0.00'
    assert ws.tables and ws.freeze_panes == "B2"


def test_text_that_looks_like_a_formula_stays_text(world):
    app, ids = world
    wb = open_xlsx(as_user(app, ids["mary"]).get("/export/opportunities.xlsx"))
    ws = wb["Opportunities"]
    col = [c.value for c in ws[1]].index("Description") + 1
    cell = ws.cell(row=2, column=col)
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")
    notes = wb["Activities"].cell(row=2, column=8)
    assert notes.data_type == "s" and notes.value == "+254 700 000000"


def test_export_uses_the_screen_filters(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    assert len(rows(open_xlsx(bob.get("/export/opportunities.xlsx"))["Opportunities"])) == 2
    only_ai = open_xlsx(bob.get(f"/export/opportunities.xlsx?area={ids['ai']}"))
    assert [d["Account"] for d in rows(only_ai["Opportunities"])] == ["Kenya Airways"]
    focused = open_xlsx(bob.get("/export/opportunities.xlsx?stage=Pipeline"))
    assert [d["Account"] for d in rows(focused["Opportunities"])] == ["NTSA"]


def test_activity_export_matches_feed_filters(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    wb = open_xlsx(bob.get("/export/activity.xlsx?type=TOR'S"))
    assert [a["Activity"] for a in rows(wb["Activities"])] == ["TOR"]
    wb = open_xlsx(bob.get("/export/activity.xlsx?from=2026-12-10&to=2026-12-10"))
    assert [a["Account"] for a in rows(wb["Activities"])] == ["Kenya Airways"]
    assert bob.get("/export/activity.xlsx?from=bad").status_code == 400


def test_empty_export_is_still_a_valid_workbook(world):
    app, ids = world
    wb = open_xlsx(as_user(app, ids["bob"]).get("/export/activity.xlsx?type=POCS"))
    assert rows(wb["Activities"]) == []
