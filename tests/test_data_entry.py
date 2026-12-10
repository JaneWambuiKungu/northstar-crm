"""
Stage 6: creating and editing deals and customers, planning activities,
and search, each checked against the access rules.
"""
from datetime import date, timedelta

import pytest

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account, TargetStream,
    Opportunity, DealStage, ActivityType, ActivityLog, PlannedActivity, FieldChange,
)


@pytest.fixture
def world(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'entry.db'}",
                      "WTF_CSRF_ENABLED": False, "TESTING": True})
    with app.app_context():
        db.create_all()
        ai, ft, sec = SolutionArea(name="AI"), SolutionArea(name="FastTrack"), SolutionArea(name="Security")
        mary_s = Specialist(full_name="Mary Mutiso", areas=[ai, ft])
        ted_s = Specialist(full_name="Ted Mbugua", areas=[sec])
        anne, james = AccountManager(canonical_name="Anne Njoroge"), AccountManager(canonical_name="James Warui")
        kq = Account(name="Kenya Airways", raw_aliases=["KENYA AIRWAYS"])
        dup = Account(name="Kenya Airways Ltd", raw_aliases=[])
        wp = TargetStream(code="WP", name="Within Plan")
        users = dict(
            bob=User(entra_object_id="o1", email="bob@x", display_name="Bob", role=UserRole.MANAGEMENT, is_admin=True),
            mary=User(entra_object_id="o2", email="mary@x", display_name="Mary", role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s),
            anne=User(entra_object_id="o3", email="anne@x", display_name="Anne", role=UserRole.ACCOUNT_MANAGER, account_manager=anne),
            pending=User(entra_object_id="o4", email="p@x", display_name="New", role=UserRole.PENDING),
        )
        sec_deal = Opportunity(specialist=ted_s, account_manager=james, account=dup, solution_area=sec,
                               deal_stage=DealStage.PIPELINE, description="Firewall refresh")
        db.session.add_all([ai, ft, sec, mary_s, ted_s, anne, james, kq, dup, wp, sec_deal, *users.values()])
        db.session.commit()
        ids = {k: v.id for k, v in users.items()}
        ids.update(ai=ai.id, ft=ft.id, sec=sec.id, mary_s=mary_s.id, ted_s=ted_s.id, anne_am=anne.id,
                   james_am=james.id, kq=kq.id, dup=dup.id, sec_deal=sec_deal.id, wp=wp.id)
    yield app, ids


def as_user(app, uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    return c


def deal_form(ids, **over):
    data = dict(account_name="kenya airways", solution_area_id=ids["ai"], specialist_id=ids["mary_s"],
                account_manager_id=ids["anne_am"], deal_stage="Pipeline", target_stream_id=ids["wp"],
                revenue="25000.50", quarter="Q1", quantity_raw="8 servers", expected_close="2027-02-28")
    data.update(over)
    return {k: ("" if v is None else str(v)) for k, v in data.items()}


def test_specialist_creates_deal_and_existing_customer_is_reused(world):
    app, ids = world
    resp = as_user(app, ids["mary"]).post("/opportunities/new", data=deal_form(ids))
    assert resp.status_code == 302
    with app.app_context():
        opp = Opportunity.query.filter_by(created_by_user_id=ids["mary"]).one()
        assert opp.account_id == ids["kq"]          # "kenya airways" matched "Kenya Airways"
        assert str(opp.revenue) == "25000.50" and opp.quantity_numeric == 8
        assert Account.query.count() == 2           # no duplicate customer created


def test_new_customer_name_creates_customer(world):
    app, ids = world
    as_user(app, ids["mary"]).post("/opportunities/new", data=deal_form(ids, account_name="Safaricom PLC"))
    with app.app_context():
        assert Account.query.filter_by(name="Safaricom PLC").count() == 1


def test_specialist_cannot_create_outside_their_areas(world):
    app, ids = world
    resp = as_user(app, ids["mary"]).post("/opportunities/new", data=deal_form(
        ids, solution_area_id=ids["sec"]))
    assert resp.status_code == 400
    with app.app_context():
        assert Opportunity.query.count() == 1


def test_specialist_must_cover_the_area(world):
    app, ids = world
    resp = as_user(app, ids["bob"]).post("/opportunities/new", data=deal_form(
        ids, solution_area_id=ids["sec"], specialist_id=ids["mary_s"]))
    assert resp.status_code == 400
    assert b"does not cover" in resp.data


def test_am_can_only_create_deals_on_their_own_accounts(world):
    app, ids = world
    anne = as_user(app, ids["anne"])
    assert anne.post("/opportunities/new", data=deal_form(ids, account_manager_id=ids["james_am"])).status_code == 400
    assert anne.post("/opportunities/new", data=deal_form(ids)).status_code == 302


def test_validation_errors_are_shown_not_saved(world):
    app, ids = world
    resp = as_user(app, ids["bob"]).post("/opportunities/new", data=deal_form(
        ids, account_name="", revenue="-5", expected_close="not a date"))
    assert resp.status_code == 400
    with app.app_context():
        assert Opportunity.query.count() == 1


def test_pending_user_cannot_open_the_form(world):
    app, ids = world
    assert as_user(app, ids["pending"]).get("/opportunities/new").status_code == 403


def test_edit_records_history_and_logs_stage_change(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    resp = bob.post(f"/opportunities/{ids['sec_deal']}/edit", data=deal_form(
        ids, account_name="Kenya Airways Ltd", solution_area_id=ids["sec"], specialist_id=ids["ted_s"],
        account_manager_id=ids["james_am"], deal_stage="Focused", revenue="900"))
    assert resp.status_code == 302
    with app.app_context():
        fields = {c.field_name for c in FieldChange.query.filter_by(record_id=ids["sec_deal"])}
        assert {"deal_stage", "revenue"} <= fields
        log = ActivityLog.query.filter_by(opportunity_id=ids["sec_deal"]).one()
        assert log.activity_type == ActivityType.STAGE_CHANGE and "Pipeline → Focused" in log.notes


def test_edit_that_would_hide_the_deal_is_refused(world):
    app, ids = world
    anne = as_user(app, ids["anne"])
    anne.post("/opportunities/new", data=deal_form(ids))
    with app.app_context():
        opp_id = Opportunity.query.filter_by(created_by_user_id=ids["anne"]).one().id
    # the AM dropdown only offers Anne herself, so posting James is rejected
    resp = anne.post(f"/opportunities/{opp_id}/edit", data=deal_form(ids, account_manager_id=ids["james_am"]))
    assert resp.status_code == 400
    with app.app_context():
        assert db.session.get(Opportunity, opp_id).account_manager_id == ids["anne_am"]


def test_cannot_edit_a_deal_you_cannot_see(world):
    app, ids = world
    assert as_user(app, ids["mary"]).get(f"/opportunities/{ids['sec_deal']}/edit").status_code == 403


def test_plan_then_complete_activity(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert bob.post(f"/opportunities/{ids['sec_deal']}/planned",
                    data={"activity_type": "TOR'S", "planned_for": tomorrow}).status_code == 302
    with app.app_context():
        plan = PlannedActivity.query.one()
        plan_id = plan.id
        assert plan.activity_type == ActivityType.TORS
    assert bob.post(f"/planned/{plan_id}/complete", data={"notes": "TOR shared"}).status_code == 302
    with app.app_context():
        plan = db.session.get(PlannedActivity, plan_id)
        assert plan.completed_log is not None and plan.completed_log.notes == "TOR shared"
        assert db.session.get(Opportunity, ids["sec_deal"]).current_activity == ActivityType.TORS
    assert bob.post(f"/planned/{plan_id}/complete", data={}).status_code == 400  # not twice


def test_log_activity_from_the_deal_page_uses_display_values(world):
    app, ids = world
    resp = as_user(app, ids["bob"]).post(f"/api/opportunities/{ids['sec_deal']}/activity",
                                         json={"activity_type": "GAP ANALYSIS"})
    assert resp.status_code == 201


def test_customers_list_is_scoped(world):
    app, ids = world
    mary = as_user(app, ids["mary"]).get("/accounts").data
    bob = as_user(app, ids["bob"]).get("/accounts").data
    assert b"Kenya Airways Ltd" not in mary   # only on Ted's Security deal
    assert b"Kenya Airways Ltd" in bob
    assert as_user(app, ids["mary"]).get(f"/accounts/{ids['dup']}").status_code == 404


def test_management_merges_duplicate_customers(world):
    app, ids = world
    bob = as_user(app, ids["bob"])
    assert bob.post(f"/accounts/{ids['dup']}/merge", data={"merge_into_id": ids["kq"]}).status_code == 302
    with app.app_context():
        assert db.session.get(Account, ids["dup"]) is None
        assert db.session.get(Opportunity, ids["sec_deal"]).account_id == ids["kq"]
        assert "Kenya Airways Ltd" in db.session.get(Account, ids["kq"]).raw_aliases
        moved = FieldChange.query.filter_by(table_name="opportunity", record_id=ids["sec_deal"],
                                            field_name="account_id").one()
        assert (moved.old_value, moved.new_value) == (str(ids["dup"]), str(ids["kq"]))
    assert as_user(app, ids["mary"]).post(f"/accounts/{ids['kq']}/merge",
                                          data={"merge_into_id": ids["dup"]}).status_code == 403


def test_search_respects_access(world):
    app, ids = world
    assert b"Firewall" not in as_user(app, ids["mary"]).get("/search?q=kenya").data
    assert b"Kenya Airways Ltd" in as_user(app, ids["bob"]).get("/search?q=firewall").data
