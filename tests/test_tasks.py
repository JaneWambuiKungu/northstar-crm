"""
Stage 7: tasks. Each person has their own list; tasks can be handed out;
a task about a deal can only go to someone who can see that deal; and
every task records exactly when it was set and finished.
"""
from datetime import date, timedelta

import pytest

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account, Opportunity, DealStage,
    Task, TaskStatus, TaskPriority, FieldChange, local_today,
)


@pytest.fixture
def world(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'tasks.db'}",
                      "WTF_CSRF_ENABLED": False, "TESTING": True})
    with app.app_context():
        db.create_all()
        ai, sec = SolutionArea(name="AI"), SolutionArea(name="Security")
        mary_s = Specialist(full_name="Mary Mutiso", areas=[ai])
        ted_s = Specialist(full_name="Ted Mbugua", areas=[sec])
        anne_am, james_am = AccountManager(canonical_name="Anne Njoroge"), AccountManager(canonical_name="James Warui")
        acct = Account(name="Equity Bank")
        users = dict(
            bob=User(entra_object_id="o1", email="bob@x", display_name="Bob", role=UserRole.MANAGEMENT),
            mary=User(entra_object_id="o2", email="mary@x", display_name="Mary", role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s),
            ted=User(entra_object_id="o3", email="ted@x", display_name="Ted", role=UserRole.SOLUTION_SPECIALIST, specialist=ted_s),
            anne=User(entra_object_id="o4", email="anne@x", display_name="Anne", role=UserRole.ACCOUNT_MANAGER, account_manager=anne_am),
            james=User(entra_object_id="o5", email="james@x", display_name="James", role=UserRole.ACCOUNT_MANAGER, account_manager=james_am),
            pending=User(entra_object_id="o6", email="p@x", display_name="New", role=UserRole.PENDING),
            left=User(entra_object_id="o7", email="l@x", display_name="Left", role=UserRole.ACCOUNT_MANAGER, is_active=False),
        )
        ai_deal = Opportunity(specialist=mary_s, account_manager=anne_am, account=acct, solution_area=ai,
                              deal_stage=DealStage.PIPELINE)
        db.session.add_all([ai, sec, mary_s, ted_s, anne_am, james_am, acct, ai_deal, *users.values()])
        db.session.commit()
        ids = {k: v.id for k, v in users.items()}
        ids.update(ai_deal=ai_deal.id, acct=acct.id)
    yield app, ids


def as_user(app, uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    return c


def task_form(**over):
    data = dict(title="Send revised quote", details="", priority="Normal",
                due_date=(local_today() + timedelta(days=2)).isoformat())
    data.update(over)
    return {k: str(v) for k, v in data.items()}


def add_task(app, title, assignee, creator, due=None, opp_id=None, status=TaskStatus.OPEN):
    with app.app_context():
        t = Task(title=title, assigned_to_user_id=assignee, created_by_user_id=creator, due_date=due,
                 opportunity_id=opp_id, status=status)
        db.session.add(t); db.session.commit()
        return t.id


def test_am_adds_own_task_with_timestamps(world):
    app, ids = world
    resp = as_user(app, ids["anne"]).post("/tasks/new", data=task_form(assigned_to_user_id=ids["anne"]))
    assert resp.status_code == 302
    with app.app_context():
        t = Task.query.one()
        assert (t.assigned_to_user_id, t.created_by_user_id, t.status) == (ids["anne"], ids["anne"], TaskStatus.OPEN)
        assert t.created_at is not None and t.completed_at is None


def test_task_is_assigned_to_me_by_default_on_the_form(world):
    app, ids = world
    html = as_user(app, ids["anne"]).get("/tasks/new").get_data(as_text=True)
    assert f'<option selected value="{ids["anne"]}">Me (Anne)</option>' in html
    assert "New</option>" not in html and "Left</option>" not in html   # pending and deactivated not offered


def test_each_person_sees_only_their_own_and_given_tasks(world):
    app, ids = world
    add_task(app, "Anne private", ids["anne"], ids["anne"])
    add_task(app, "James private", ids["james"], ids["james"])
    add_task(app, "Anne asked Mary", ids["mary"], ids["anne"])
    anne = as_user(app, ids["anne"])
    mine = anne.get("/tasks").get_data(as_text=True)
    assert "Anne private" in mine and "James private" not in mine and "Anne asked Mary" not in mine
    given = anne.get("/tasks?view=given").get_data(as_text=True)
    assert "Anne asked Mary" in given and "Anne private" not in given
    assert "Anne asked Mary" in as_user(app, ids["mary"]).get("/tasks").get_data(as_text=True)
    # "everyone" is management only; for others it falls back to their own list
    assert "James private" not in anne.get("/tasks?view=all").get_data(as_text=True)
    assert "James private" in as_user(app, ids["bob"]).get(f"/tasks?view=all&person={ids['james']}").get_data(as_text=True)


def test_cannot_open_or_change_someone_elses_task(world):
    app, ids = world
    tid = add_task(app, "James private", ids["james"], ids["james"])
    anne = as_user(app, ids["anne"])
    assert anne.get(f"/tasks/{tid}/edit").status_code == 404
    assert anne.post(f"/tasks/{tid}/done").status_code == 404
    with app.app_context():
        assert db.session.get(Task, tid).status == TaskStatus.OPEN


def test_done_records_time_and_history_and_reopen_clears_it(world):
    app, ids = world
    tid = add_task(app, "Chase PO", ids["anne"], ids["anne"])
    anne = as_user(app, ids["anne"])
    assert anne.post(f"/tasks/{tid}/done").status_code == 302
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.status == TaskStatus.DONE and t.completed_at is not None
        change = FieldChange.query.filter_by(table_name="task", record_id=tid, field_name="status").one()
        assert change.new_value == "Done" and change.changed_by_user_id == ids["anne"]
    anne.post(f"/tasks/{tid}/reopen")
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.status == TaskStatus.OPEN and t.completed_at is None


def test_deal_task_only_goes_to_people_who_can_see_the_deal(world):
    app, ids = world
    anne = as_user(app, ids["anne"])
    # Ted (Security) can't see Anne's AI deal, so he can't be given a task about it
    resp = anne.post("/tasks/new", data=task_form(assigned_to_user_id=ids["ted"], opportunity_id=ids["ai_deal"]))
    assert resp.status_code == 400
    assert as_user(app, ids["anne"]).post("/tasks/new", data=task_form(
        assigned_to_user_id=ids["mary"], opportunity_id=ids["ai_deal"])).status_code == 302
    with app.app_context():
        t = Task.query.one()
        assert t.assigned_to_user_id == ids["mary"] and t.account_id == ids["acct"]


def test_cannot_attach_task_to_unseen_deal(world):
    app, ids = world
    resp = as_user(app, ids["ted"]).post("/tasks/new", data=task_form(
        assigned_to_user_id=ids["ted"], opportunity_id=ids["ai_deal"]))
    assert resp.status_code == 403
    with app.app_context():
        assert Task.query.count() == 0


def test_cannot_give_task_to_pending_or_deactivated(world):
    app, ids = world
    anne = as_user(app, ids["anne"])
    for who in ("pending", "left"):
        assert anne.post("/tasks/new", data=task_form(assigned_to_user_id=ids[who])).status_code == 400


def test_validation_errors_keep_input(world):
    app, ids = world
    resp = as_user(app, ids["anne"]).post("/tasks/new", data=task_form(title="", assigned_to_user_id=ids["anne"]))
    assert resp.status_code == 400 and "Say what needs doing" in resp.get_data(as_text=True)


def test_overdue_grouping_and_badge(world):
    app, ids = world
    today = local_today()
    add_task(app, "Late one", ids["anne"], ids["anne"], due=today - timedelta(days=1))
    add_task(app, "Due today", ids["anne"], ids["anne"], due=today)
    add_task(app, "Old done", ids["anne"], ids["anne"], due=today - timedelta(days=9), status=TaskStatus.DONE)
    html = as_user(app, ids["anne"]).get("/tasks").get_data(as_text=True)
    assert html.index("Overdue") < html.index("Late one") < html.index("Today") < html.index("Due today")
    assert "Old done" not in html                       # open view hides finished tasks
    assert 'nav-count nav-count-alert' in html and '>2</span>' in html
    with app.app_context():
        assert Task.query.filter_by(title="Late one").one().is_overdue()


def test_edit_reassigns_and_is_recorded(world):
    app, ids = world
    tid = add_task(app, "Book demo room", ids["anne"], ids["anne"])
    resp = as_user(app, ids["anne"]).post(f"/tasks/{tid}/edit", data=task_form(
        title="Book demo room", assigned_to_user_id=ids["james"], priority="High"))
    assert resp.status_code == 302
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.assigned_to_user_id == ids["james"] and t.priority == TaskPriority.HIGH
        fields = {c.field_name for c in FieldChange.query.filter_by(table_name="task", record_id=tid)}
        assert {"assigned_to_user_id", "priority"} <= fields
    # Anne handed it out, so she can still follow it up
    assert "Book demo room" in as_user(app, ids["anne"]).get("/tasks?view=given").get_data(as_text=True)


def test_deal_page_shows_only_tasks_the_viewer_may_see(world):
    app, ids = world
    add_task(app, "Bob's own note", ids["bob"], ids["bob"], opp_id=ids["ai_deal"])
    add_task(app, "Mary prep demo", ids["mary"], ids["anne"], opp_id=ids["ai_deal"])
    mary_view = as_user(app, ids["mary"]).get(f"/opportunities/{ids['ai_deal']}").get_data(as_text=True)
    assert "Mary prep demo" in mary_view and "Bob&#39;s own note" not in mary_view
    bob_view = as_user(app, ids["bob"]).get(f"/opportunities/{ids['ai_deal']}").get_data(as_text=True)
    assert "Mary prep demo" in bob_view and "Bob&#39;s own note" in bob_view


def test_pending_user_has_no_tasks(world):
    app, ids = world
    assert as_user(app, ids["pending"]).get("/tasks").status_code == 403
    assert as_user(app, ids["pending"]).post("/tasks/new", data=task_form(assigned_to_user_id=ids["pending"])).status_code == 403
