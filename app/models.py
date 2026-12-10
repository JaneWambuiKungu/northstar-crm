"""
Normalized schema for the Northstar CRM.

Derived from inspecting SS_Northstar_Reporting_template_-_Quantity_2.xlsx:
7 specialist tabs with an inconsistent column union, no activity timestamps,
and account-manager names typed inconsistently across tabs. This schema
fixes all three: one shared vocabulary, a real audit-trail table, and a
single AccountManager row per real person (see migrations/seed_from_excel.py
for the exact name-dedup mapping applied on import).
"""
import enum
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from sqlalchemy import UniqueConstraint

db = SQLAlchemy()


def utcnow():
    """Timezone-aware replacement for the deprecated datetime.utcnow()."""
    return datetime.now(timezone.utc)


# Times are stored in UTC. "Today" for due dates and overdue flags is the
# office's date, so a task due today isn't overdue at 01:00 in Nairobi.
LOCAL_TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "Africa/Nairobi"))


def local_today():
    return datetime.now(LOCAL_TZ).date()


# ---------------------------------------------------------------------------
# Reference / lookup tables
# ---------------------------------------------------------------------------

class SolutionArea(db.Model):
    """Datacentre, AWS, AI, FastTrack, Infra, Azure, Messaging & Applications,
    Security — the 8 areas found in the workbook. This is the first axis of
    the access model: a specialist (and their rows) belong to exactly one
    area unless explicitly granted more (see SpecialistSolutionArea)."""
    __tablename__ = "solution_area"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)


class TargetStream(db.Model):
    """WP / WS / NS / C — the same codes the SSAM Tracker and SSAM Dashboard
    use as column headers, so this table is the shared key tying specialist
    pipeline rows to account-manager targets."""
    __tablename__ = "target_stream"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(8), unique=True, nullable=False)  # WP, WS, NS, C
    name = db.Column(db.String(64), nullable=False)


class DealStage(str, enum.Enum):
    PIPELINE = "Pipeline"
    FOCUSED = "Focused"
    CLOSED_WON = "Closed-Won"
    CLOSED = "Closed"
    CLOSED_LOST = "Closed Lost"


class ActivityType(str, enum.Enum):
    """The 11 activity values found across all 7 tabs. This is the real
    'stage' vocabulary the user cares about timestamping (TOR, Meeting,
    Demo, etc.) — Deal Stage above is the deal's commercial status, this is
    the work done to get there."""
    SIZING = "SIZING"
    GAP_ANALYSIS = "GAP ANALYSIS"
    MEETINGS = "MEETINGS"
    PRESENTATIONS = "PRESENTATIONS"
    WORKSHOPS = "WORKSHOPS"
    TORS = "TOR'S"
    DEMOS = "DEMOS"
    POCS = "POCS"
    DEAL_REGISTRATION = "DEAL REGISTRATION"
    CUSTOMER_SUCCESS_REFS = "CUSTOMER SUCCESS/REF'S"
    T_36 = "T-36"
    # Not in the original workbook — added for the Kanban board's drag-to-move
    # interaction (Salesforce/Pipedrive-style): moving a card between stage
    # columns without logging a specific activity still needs an audited row,
    # it just isn't one of the 11 real activity types above.
    STAGE_CHANGE = "STAGE CHANGE"

    @property
    def label(self):
        """Short, readable name for screens and column headers."""
        return _ACTIVITY_LABELS.get(self.value, self.value.title())


_ACTIVITY_LABELS = {
    "TOR'S": "TOR", "MEETINGS": "Meeting", "DEMOS": "Demo", "POCS": "PoC", "PRESENTATIONS": "Presentation",
    "WORKSHOPS": "Workshop", "SIZING": "Sizing", "GAP ANALYSIS": "Gap analysis",
    "DEAL REGISTRATION": "Deal registration", "CUSTOMER SUCCESS/REF'S": "Customer reference",
    "T-36": "T-36", "STAGE CHANGE": "Stage change",
}


class UserRole(str, enum.Enum):
    PENDING = "pending"  # first login, before an admin assigns a real role — sees nothing
    SOLUTION_SPECIALIST = "solution_specialist"
    ACCOUNT_MANAGER = "account_manager"
    MANAGEMENT = "management"  # Bob + leadership: sees everything, both axes


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------

class User(UserMixin, db.Model):
    """Every login. Entra ID is the identity provider — object_id is the
    Entra ID 'oid' claim, the only thing we trust to identify a person.

    UserMixin supplies is_authenticated/is_active/is_anonymous/get_id() for
    Flask-Login's @login_required and current_user — without it, every
    @login_required route 500s the instant a real session hits it, since
    Flask-Login calls current_user.is_authenticated on every request. That
    gap was invisible until now because the RBAC tests call scoped_opportunities()
    directly with plain User objects, never through a real Flask-Login session."""
    __tablename__ = "app_user"
    id = db.Column(db.Integer, primary_key=True)
    entra_object_id = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False)
    display_name = db.Column(db.String(255), nullable=False)
    role = db.Column(db.Enum(UserRole), nullable=False)

    # Set when role == SOLUTION_SPECIALIST
    specialist_id = db.Column(db.Integer, db.ForeignKey("specialist.id"), nullable=True)
    # Set when role == ACCOUNT_MANAGER
    account_manager_id = db.Column(db.Integer, db.ForeignKey("account_manager.id"), nullable=True)

    specialist = db.relationship("Specialist")
    account_manager = db.relationship("AccountManager")

    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    # Admin is a permission, separate from role: an admin can add people,
    # assign roles and grant or remove admin. It does NOT widen what deals
    # they can see; that comes only from their role. Granted in the app
    # (Admin > Users) or with `flask grant-admin <email>`, never in code.
    is_admin = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())


class Specialist(db.Model):
    """George, Amwata, Mary, Opiyo, Peter, Kimiti, Ted — one row each,
    replacing 'one tab per specialist' with 'one row per specialist'."""
    __tablename__ = "specialist"
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(255), nullable=False)

    areas = db.relationship(
        "SolutionArea", secondary="specialist_solution_area", backref="specialists"
    )


class SpecialistSolutionArea(db.Model):
    """Many-to-many: almost every specialist maps to exactly one area, but
    Mary's tab mixed AI and FastTrack rows — rather than silently picking
    one, this makes that an explicit, visible grant instead of a bug."""
    __tablename__ = "specialist_solution_area"
    specialist_id = db.Column(db.Integer, db.ForeignKey("specialist.id"), primary_key=True)
    solution_area_id = db.Column(db.Integer, db.ForeignKey("solution_area.id"), primary_key=True)


class AccountManager(db.Model):
    """One row per real AM. The raw workbook has 17 distinct name strings
    for what look like ~12-13 real people (case differences, word-order
    swaps like 'Godwin Anode' / 'Anode Godwin'). canonical_name is the
    cleaned value; raw_aliases keeps what the source files actually said,
    for traceability back to the Excel export."""
    __tablename__ = "account_manager"
    id = db.Column(db.Integer, primary_key=True)
    canonical_name = db.Column(db.String(255), unique=True, nullable=False)
    raw_aliases = db.Column(db.JSON, default=list)  # e.g. ["James Warui", "James warui"]


class Account(db.Model):
    __tablename__ = "account"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), unique=True, nullable=False)
    # Every spelling the workbook used for this customer ("KENYA AIRWAYS",
    # "kenya Airways"), kept for tracing figures back to Excel.
    raw_aliases = db.Column(db.JSON, default=list)


# ---------------------------------------------------------------------------
# The pipeline itself
# ---------------------------------------------------------------------------

class Opportunity(db.Model):
    """One row = one opportunity on one account, owned by one specialist
    and one AM. This replaces all 7 specialist tabs with one table and one
    shared schema (the union of columns the tabs actually used, cleaned)."""
    __tablename__ = "opportunity"

    id = db.Column(db.Integer, primary_key=True)

    specialist_id = db.Column(db.Integer, db.ForeignKey("specialist.id"), nullable=False)
    # Nullable: 6 deals in the workbook have no AM typed in. They are kept
    # (dropping them lost real revenue) and shown as "Unassigned" until
    # someone assigns an AM.
    account_manager_id = db.Column(db.Integer, db.ForeignKey("account_manager.id"), nullable=True)
    account_id = db.Column(db.Integer, db.ForeignKey("account.id"), nullable=False)
    solution_area_id = db.Column(db.Integer, db.ForeignKey("solution_area.id"), nullable=False)
    target_stream_id = db.Column(db.Integer, db.ForeignKey("target_stream.id"), nullable=True)

    deal_stage = db.Column(db.Enum(DealStage), nullable=False, default=DealStage.PIPELINE)
    current_activity = db.Column(db.Enum(ActivityType), nullable=True)

    description = db.Column(db.Text, nullable=True)
    use_cases = db.Column(db.Text, nullable=True)
    products = db.Column(db.String(255), nullable=True)
    # Source data is inconsistent here — most rows are a plain number (9, 200),
    # but some specialists type units into the cell ("8 servers"). quantity_raw
    # keeps exactly what was typed; quantity_numeric is the parsed int when one
    # could be extracted, NULL otherwise — never silently truncated or guessed.
    quantity_raw = db.Column(db.String(64), nullable=True)
    quantity_numeric = db.Column(db.Integer, nullable=True)
    profit = db.Column(db.Numeric(14, 2), nullable=True)
    revenue = db.Column(db.Numeric(14, 2), nullable=True)
    expected_close = db.Column(db.Date, nullable=True)
    quarter = db.Column(db.String(8), nullable=True)  # validated against an allow-list, see forms.py

    # "Number of Activities" as hand-typed in the workbook. Kept for history
    # only: it has no dates and no detail. New work is counted from
    # activity_log, which does.
    legacy_activity_count = db.Column(db.Integer, nullable=True)

    # Who created the deal in the app. NULL for deals imported from the workbook.
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=True)

    # Where this row came from in the workbook, so any figure can be traced
    # back to the exact Excel cell during reconciliation. NULL for deals
    # created in the app.
    source_sheet = db.Column(db.String(64), nullable=True)
    source_row = db.Column(db.Integer, nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    specialist = db.relationship("Specialist", backref="opportunities")
    account_manager = db.relationship("AccountManager", backref="opportunities")
    account = db.relationship("Account", backref="opportunities")
    solution_area = db.relationship("SolutionArea", backref="opportunities")
    target_stream = db.relationship("TargetStream", backref="opportunities")
    created_by = db.relationship("User", foreign_keys=[created_by_user_id])

    @property
    def account_manager_name(self):
        return self.account_manager.canonical_name if self.account_manager else "Unassigned"


class ActivityLog(db.Model):
    """THE feature the Excel workbook never had: a timestamped, audited
    record of every activity/stage change. One row per event, never
    overwritten — this table IS the audit trail Bob and management read
    from, and is what the Excel export's 'Number of Activities' column is
    now computed from (count of rows here), not a hand-typed number."""
    __tablename__ = "activity_log"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opportunity.id"), nullable=False)

    activity_type = db.Column(db.Enum(ActivityType), nullable=False)
    deal_stage_at_time = db.Column(db.Enum(DealStage), nullable=False)

    completed_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    completed_by_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False)
    notes = db.Column(db.Text, nullable=True)

    opportunity = db.relationship("Opportunity", backref="activity_log")
    completed_by = db.relationship("User")

    __table_args__ = (
        # Guards against double-logging the exact same event twice from a
        # double-click — not against logging the same activity type again
        # later (TOR done twice on a re-opened deal is legitimate).
        UniqueConstraint("opportunity_id", "activity_type", "completed_at", name="uq_activity_event"),
        # The management feed reads "everything in the last N days, newest
        # first", which this index answers without scanning the table.
        db.Index("ix_activity_log_completed_at", "completed_at"),
    )


# ---------------------------------------------------------------------------
# Stage 2: planned work, account-manager tasks, and full change history
# ---------------------------------------------------------------------------

class PlannedActivity(db.Model):
    """Work that is scheduled but not done yet: "TOR with KCB due 15 Jan".

    ActivityLog answers "what happened, when, by whom" and is never edited.
    This table answers "what is coming up, and is it late?". When the work
    is done, an ActivityLog row is written and linked here through
    completed_log_id, so management can compare planned vs actual dates.
    """
    __tablename__ = "planned_activity"

    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opportunity.id"), nullable=False, index=True)
    activity_type = db.Column(db.Enum(ActivityType), nullable=False)
    planned_for = db.Column(db.Date, nullable=False, index=True)
    owner_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False)
    notes = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False)
    completed_log_id = db.Column(db.Integer, db.ForeignKey("activity_log.id"), nullable=True, unique=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)

    opportunity = db.relationship("Opportunity", backref="planned_activities")
    owner = db.relationship("User", foreign_keys=[owner_user_id])
    created_by = db.relationship("User", foreign_keys=[created_by_user_id])
    completed_log = db.relationship("ActivityLog")

    @property
    def is_open(self):
        return self.completed_log_id is None and self.cancelled_at is None

    def is_overdue(self, today=None):
        today = today or local_today()
        return self.is_open and self.planned_for < today


class TaskStatus(str, enum.Enum):
    OPEN = "Open"
    DONE = "Done"
    CANCELLED = "Cancelled"


class TaskPriority(str, enum.Enum):
    LOW = "Low"
    NORMAL = "Normal"
    HIGH = "High"


class Task(db.Model):
    """A to-do item for one person, usually an account manager:
    "Send revised quote to Equity", "Chase PO from Safaricom".

    A task can be tied to a deal, to an account, or to neither (a personal
    reminder). Who can see a task is decided in app/rbac.py, like deals.
    """
    __tablename__ = "task"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    details = db.Column(db.Text, nullable=True)
    status = db.Column(db.Enum(TaskStatus), nullable=False, default=TaskStatus.OPEN)
    priority = db.Column(db.Enum(TaskPriority), nullable=False, default=TaskPriority.NORMAL)
    due_date = db.Column(db.Date, nullable=True, index=True)

    assigned_to_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False, index=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("opportunity.id"), nullable=True)
    account_id = db.Column(db.Integer, db.ForeignKey("account.id"), nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=False)
    completed_at = db.Column(db.DateTime, nullable=True)

    assigned_to = db.relationship("User", foreign_keys=[assigned_to_user_id])
    created_by = db.relationship("User", foreign_keys=[created_by_user_id])
    opportunity = db.relationship("Opportunity", backref="tasks")
    account = db.relationship("Account", backref="tasks")

    def is_overdue(self, today=None):
        today = today or local_today()
        return self.status == TaskStatus.OPEN and self.due_date is not None and self.due_date < today


class FieldChange(db.Model):
    """One row per field whose value changed: the "who changed the revenue
    from 2M to 5M, and when" history that Excel could never give.

    Rows are written automatically by app/audit.py whenever a tracked
    record is saved, so no screen can forget to record a change.
    """
    __tablename__ = "field_change"

    id = db.Column(db.Integer, primary_key=True)
    table_name = db.Column(db.String(64), nullable=False)
    record_id = db.Column(db.Integer, nullable=False)
    field_name = db.Column(db.String(64), nullable=False)
    old_value = db.Column(db.Text, nullable=True)
    new_value = db.Column(db.Text, nullable=True)
    changed_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    # NULL means the system made the change (for example the workbook import).
    changed_by_user_id = db.Column(db.Integer, db.ForeignKey("app_user.id"), nullable=True)

    changed_by = db.relationship("User")

    __table_args__ = (
        db.Index("ix_field_change_record", "table_name", "record_id", "changed_at"),
    )
