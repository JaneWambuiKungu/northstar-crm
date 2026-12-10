"""
Automatic field-level change history.

Before every database save (SQLAlchemy's "before_flush" event) we look at
each changed record of a tracked type, compare old and new values column by
column, and add a FieldChange row for each difference. Because this hooks
the database session itself, every screen, API call and script is covered,
including ones written in the future.

Tracked: the columns listed in TRACKED below. Timestamps that change on
every save (updated_at) are deliberately excluded, they are noise.
"""
import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import event, inspect

from app.models import db, FieldChange, Opportunity, Account, Task, PlannedActivity, User

TRACKED = {
    Opportunity: [
        "specialist_id", "account_manager_id", "account_id", "solution_area_id",
        "target_stream_id", "deal_stage", "current_activity", "description",
        "use_cases", "products", "quantity_raw", "quantity_numeric", "profit",
        "revenue", "expected_close", "quarter",
    ],
    Account: ["name"],
    Task: ["title", "details", "status", "priority", "due_date",
           "assigned_to_user_id", "opportunity_id", "account_id"],
    PlannedActivity: ["activity_type", "planned_for", "owner_user_id", "notes", "cancelled_at"],
    User: ["role", "specialist_id", "account_manager_id", "is_active", "is_admin"],
}


def _to_text(value):
    if value is None:
        return None
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _current_user_id():
    try:
        from flask import has_request_context
        from flask_login import current_user
        if has_request_context() and current_user.is_authenticated:
            return current_user.id
    except Exception:
        pass
    return None


@event.listens_for(db.session.__class__, "before_flush", propagate=True)
def _record_field_changes(session, flush_context, instances):
    user_id = None
    user_looked_up = False
    for obj in list(session.dirty):
        fields = TRACKED.get(type(obj))
        if not fields or not session.is_modified(obj, include_collections=False):
            continue
        state = inspect(obj)
        for name in fields:
            history = state.attrs[name].history
            if not history.has_changes():
                continue
            old = history.deleted[0] if history.deleted else None
            new = history.added[0] if history.added else None
            if _to_text(old) == _to_text(new):
                continue
            if not user_looked_up:
                user_id, user_looked_up = _current_user_id(), True
            session.add(FieldChange(
                table_name=obj.__tablename__,
                record_id=obj.id,
                field_name=name,
                old_value=_to_text(old),
                new_value=_to_text(new),
                changed_by_user_id=user_id,
            ))


def _enable_active_history():
    """After a commit SQLAlchemy forgets loaded values. Without this, setting
    a field would not know its old value and history would show "None ->
    new". A "set" listener with active_history=True makes SQLAlchemy load
    the old value first, for tracked fields only."""
    for model, fields in TRACKED.items():
        for name in fields:
            event.listen(getattr(model, name), "set", lambda *a, **k: None, active_history=True)


_enable_active_history()
