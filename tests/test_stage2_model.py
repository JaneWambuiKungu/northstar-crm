"""
Stage 2: planned activities, tasks and the automatic change history.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account,
    Opportunity, DealStage, ActivityType, ActivityLog, PlannedActivity,
    Task, TaskStatus, FieldChange,
)


@pytest.fixture
def ctx(tmp_path):
    app = create_app()
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{tmp_path / 't.db'}"
    with app.app_context():
        db.create_all()
        area = SolutionArea(name="AI")
        spec = Specialist(full_name="Mary Mutiso", areas=[area])
        am = AccountManager(canonical_name="Anne Njoroge", raw_aliases=[])
        acct = Account(name="Example Bank")
        mary = User(entra_object_id="oid-mary", email="mary@x", display_name="Mary",
                    role=UserRole.SOLUTION_SPECIALIST, specialist=spec)
        opp = Opportunity(specialist=spec, account_manager=am, account=acct,
                          solution_area=area, deal_stage=DealStage.PIPELINE,
                          revenue=Decimal("2000000.00"))
        db.session.add_all([area, spec, am, acct, mary, opp])
        db.session.commit()
        yield app, mary, opp
        db.session.remove()
        db.drop_all()


def test_new_records_write_no_history(ctx):
    assert FieldChange.query.count() == 0


def test_change_is_recorded_with_old_and_new_value(ctx):
    app, mary, opp = ctx
    opp.revenue = Decimal("5000000.00")
    opp.deal_stage = DealStage.FOCUSED
    db.session.commit()
    rows = {c.field_name: c for c in FieldChange.query.all()}
    assert rows["revenue"].old_value == "2000000.00"
    assert rows["revenue"].new_value == "5000000.00"
    assert rows["deal_stage"].old_value == "Pipeline"
    assert rows["deal_stage"].new_value == "Focused"
    assert rows["revenue"].changed_by_user_id is None  # no signed-in user: system change


def test_change_records_the_signed_in_user(ctx):
    app, mary, opp = ctx
    from flask_login import login_user
    with app.test_request_context():
        login_user(mary)
        opp.description = "Copilot rollout"
        db.session.commit()
    change = FieldChange.query.filter_by(field_name="description").one()
    assert change.changed_by_user_id == mary.id


def test_saving_without_a_real_change_records_nothing(ctx):
    app, mary, opp = ctx
    opp.revenue = Decimal("2000000.00")  # same value
    db.session.commit()
    assert FieldChange.query.count() == 0


def test_planned_activity_overdue_until_completed(ctx):
    app, mary, opp = ctx
    today = date(2026, 12, 10)
    plan = PlannedActivity(opportunity=opp, activity_type=ActivityType.TORS,
                           planned_for=today - timedelta(days=1),
                           owner_user_id=mary.id, created_by_user_id=mary.id)
    db.session.add(plan); db.session.commit()
    assert plan.is_overdue(today)

    log = ActivityLog(opportunity_id=opp.id, activity_type=ActivityType.TORS,
                      deal_stage_at_time=opp.deal_stage, completed_by_user_id=mary.id)
    db.session.add(log); db.session.flush()
    plan.completed_log_id = log.id
    db.session.commit()
    assert not plan.is_open
    assert not plan.is_overdue(today)


def test_task_overdue_rules(ctx):
    app, mary, opp = ctx
    today = date(2026, 12, 10)
    task = Task(title="Send quote", assigned_to_user_id=mary.id,
                created_by_user_id=mary.id, opportunity=opp,
                due_date=today - timedelta(days=2))
    db.session.add(task); db.session.commit()
    assert task.status == TaskStatus.OPEN
    assert task.is_overdue(today)
    task.status = TaskStatus.DONE
    db.session.commit()
    assert not task.is_overdue(today)
    assert FieldChange.query.filter_by(table_name="task", field_name="status").one().new_value == "Done"
