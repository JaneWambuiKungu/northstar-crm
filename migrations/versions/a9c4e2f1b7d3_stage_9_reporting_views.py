"""Stage 9: reporting schema for Power BI.

Read-only views in a separate schema, `reporting`, so Power BI never reads
the application tables directly:
  - names instead of ids, readable labels instead of enum codes,
  - times converted to Nairobi time,
  - a stable contract: the app's tables can change, the views keep their
    columns (change a view only in a new migration),
  - one place to grant access: the powerbi_reader role sees this schema
    and nothing else (see `flask reporting-reader`).

user_deal_access lists, for every active user, the deals they may see,
using the same rules as app/rbac.py. Power BI row-level security filters
on it with USERPRINCIPALNAME().

Postgres only. On SQLite (laptop lessons) this migration does nothing.

Revision ID: a9c4e2f1b7d3
Revises: 31386341c480
"""
from alembic import op

revision = "a9c4e2f1b7d3"
down_revision = "31386341c480"
branch_labels = None
depends_on = None

TZ = "Africa/Nairobi"


def local(col):
    return f"(({col}) AT TIME ZONE 'UTC') AT TIME ZONE '{TZ}'"


# Frozen copies of the labels (a migration must not import app code that may change).
STAGE = """CASE {c}::text WHEN 'PIPELINE' THEN 'Pipeline' WHEN 'FOCUSED' THEN 'Focused'
  WHEN 'CLOSED_WON' THEN 'Closed-Won' WHEN 'CLOSED' THEN 'Closed' WHEN 'CLOSED_LOST' THEN 'Closed Lost' END"""
ACTIVITY = """CASE {c}::text WHEN 'TORS' THEN 'TOR' WHEN 'MEETINGS' THEN 'Meeting' WHEN 'DEMOS' THEN 'Demo'
  WHEN 'POCS' THEN 'PoC' WHEN 'PRESENTATIONS' THEN 'Presentation' WHEN 'WORKSHOPS' THEN 'Workshop'
  WHEN 'SIZING' THEN 'Sizing' WHEN 'GAP_ANALYSIS' THEN 'Gap analysis' WHEN 'DEAL_REGISTRATION' THEN 'Deal registration'
  WHEN 'CUSTOMER_SUCCESS_REFS' THEN 'Customer reference' WHEN 'T_36' THEN 'T-36' WHEN 'STAGE_CHANGE' THEN 'Stage change' END"""

VIEWS = {
    "deal": f"""
SELECT o.id AS deal_id, a.name AS account, COALESCE(am.canonical_name, 'Unassigned') AS account_manager,
       sa.name AS solution_area, sp.full_name AS specialist, ts.code AS target_stream,
       {STAGE.format(c='o.deal_stage')} AS deal_stage,
       o.deal_stage::text IN ('PIPELINE', 'FOCUSED') AS is_open,
       {ACTIVITY.format(c='o.current_activity')} AS workbook_activity,
       o.legacy_activity_count AS workbook_activity_count,
       o.revenue, o.profit, o.expected_close, o.quarter, o.products, o.quantity_numeric,
       {local('o.created_at')} AS created_at, {local('o.updated_at')} AS updated_at
FROM opportunity o
JOIN account a ON a.id = o.account_id
JOIN solution_area sa ON sa.id = o.solution_area_id
JOIN specialist sp ON sp.id = o.specialist_id
LEFT JOIN account_manager am ON am.id = o.account_manager_id
LEFT JOIN target_stream ts ON ts.id = o.target_stream_id""",
    "activity": f"""
SELECT l.id AS activity_id, l.opportunity_id AS deal_id, {ACTIVITY.format(c='l.activity_type')} AS activity,
       l.activity_type::text <> 'STAGE_CHANGE' AS is_work,
       {local('l.completed_at')} AS completed_at, ({local('l.completed_at')})::date AS completed_date,
       {STAGE.format(c='l.deal_stage_at_time')} AS stage_then, u.display_name AS logged_by
FROM activity_log l JOIN app_user u ON u.id = l.completed_by_user_id""",
    "planned_activity": f"""
SELECT p.id AS planned_id, p.opportunity_id AS deal_id, {ACTIVITY.format(c='p.activity_type')} AS activity,
       p.planned_for, u.display_name AS owner,
       CASE WHEN p.completed_log_id IS NOT NULL THEN 'Done' WHEN p.cancelled_at IS NOT NULL THEN 'Cancelled'
            ELSE 'Open' END AS status,
       {local('l.completed_at')} AS done_at
FROM planned_activity p JOIN app_user u ON u.id = p.owner_user_id
LEFT JOIN activity_log l ON l.id = p.completed_log_id""",
    "task": f"""
SELECT t.id AS task_id, t.opportunity_id AS deal_id, t.title, ua.display_name AS assigned_to,
       uc.display_name AS created_by, initcap(t.status::text) AS status, initcap(t.priority::text) AS priority,
       t.due_date, {local('t.created_at')} AS created_at, {local('t.completed_at')} AS completed_at
FROM task t JOIN app_user ua ON ua.id = t.assigned_to_user_id JOIN app_user uc ON uc.id = t.created_by_user_id""",
    # Same rules as app/rbac.py scoped_opportunities. tests/test_reporting.py checks they agree.
    "user_deal_access": """
SELECT lower(u.email) AS email, o.id AS deal_id
FROM app_user u JOIN opportunity o ON u.role::text = 'MANAGEMENT'
WHERE u.is_active
UNION
SELECT lower(u.email), o.id
FROM app_user u
JOIN specialist_solution_area ssa ON ssa.specialist_id = u.specialist_id
JOIN opportunity o ON o.solution_area_id = ssa.solution_area_id
WHERE u.is_active AND u.role::text = 'SOLUTION_SPECIALIST'
UNION
SELECT lower(u.email), o.id
FROM app_user u JOIN opportunity o ON o.account_manager_id = u.account_manager_id
WHERE u.is_active AND u.role::text = 'ACCOUNT_MANAGER'""",
}


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE SCHEMA IF NOT EXISTS reporting")
    for name, sql in VIEWS.items():
        op.execute(f"CREATE OR REPLACE VIEW reporting.{name} AS {sql}")


def downgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    for name in reversed(list(VIEWS)):
        op.execute(f"DROP VIEW IF EXISTS reporting.{name}")
    op.execute("DROP SCHEMA IF EXISTS reporting")
