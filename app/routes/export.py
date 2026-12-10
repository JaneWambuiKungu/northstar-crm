"""
Export to Excel. Two files:
  /export/opportunities.xlsx  anyone with a role: the deals they can see,
                              with the same filters as the Opportunities
                              screen, plus their activities and tasks.
  /export/activity.xlsx       management: the All activity feed, with its
                              filters.
Each export is written to the application log (who, what, how many rows),
so there is a record of data leaving the system.
"""
from datetime import datetime

from flask import Blueprint, Response, abort, current_app, request, url_for
from flask_login import login_required, current_user

from app.exports import SheetSpec, build_workbook, export_filename, to_local, MONEY, DATE, DATETIME
from app.models import db, ActivityLog, ActivityType, Opportunity, Specialist, UserRole, LOCAL_TZ
from app.rbac import scoped_opportunities, scoped_tasks
from app.routes.team import (
    KEY_TYPES, _latest_by_type, _next_planned, activity_filters, require_management,
)
from app.routes.views import filtered_opportunities

export_bp = Blueprint("export", __name__)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

DEAL_COLUMNS = [
    ("Account", 28, None), ("AM", 20, None), ("Solution Area", 16, None), ("Specialist", 20, None),
    ("Target Stream", 14, None), ("Deal Stage", 12, None), ("ACTIVITY", 16, None),
    ("Number of Activities (workbook)", 14, "0"), ("Activities logged in Northstar", 14, "0"),
    ("Description", 40, None), ("Use Cases", 30, None), ("Products", 24, None), ("Quantity", 12, None),
    ("Profit", 14, MONEY), ("Revenue", 14, MONEY), ("Expected Close", 13, DATE), ("Quarter", 9, None),
    ("Last activity", 16, None), ("Last activity date", 17, DATETIME),
    *[(f"Latest {t.label}", 17, DATETIME) for t in KEY_TYPES],
    ("Next planned", 14, None), ("Next planned date", 13, DATE),
    ("Created", 17, DATETIME), ("Last updated", 17, DATETIME), ("Northstar ID", 10, "0"), ("Link", 40, None),
]
ACTIVITY_COLUMNS = [
    ("When", 17, DATETIME), ("Account", 28, None), ("Activity", 18, None), ("Specialist", 20, None),
    ("Solution Area", 16, None), ("Stage then", 12, None), ("Logged by", 20, None), ("Notes", 40, None),
    ("Northstar deal ID", 10, "0"),
]
TASK_COLUMNS = [
    ("Task", 40, None), ("For", 20, None), ("From", 20, None), ("Status", 11, None), ("Priority", 9, None),
    ("Due", 13, DATE), ("Account", 28, None), ("Set", 17, DATETIME), ("Completed", 17, DATETIME),
    ("Northstar deal ID", 10, "0"),
]


def _require_member():
    if not current_user.is_active or current_user.role == UserRole.PENDING:
        abort(403)


def _activity_rows(entries):
    return [[to_local(e.completed_at), e.opportunity.account.name, e.activity_type.label,
             e.opportunity.specialist.full_name, e.opportunity.solution_area.name,
             e.deal_stage_at_time.value, e.completed_by.display_name, e.notes, e.opportunity_id]
            for e in entries]


def _send(data, kind, rows):
    current_app.logger.info("export kind=%s user_id=%s rows=%s args=%s",
                            kind, current_user.id, rows, dict(request.args))
    return Response(data, mimetype=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{export_filename(kind)}"',
        "Cache-Control": "no-store",     # don't leave client data in shared caches
    })


def _about(title, scope, filters, counts):
    return [
        ("Report", title),
        ("Exported", datetime.now(LOCAL_TZ).strftime("%d %b %Y %H:%M") + " (Nairobi time)"),
        ("Exported by", current_user.display_name),
        ("What you can see", scope),
        ("Filters", filters or "None"),
        *[(k, v) for k, v in counts],
        ("Money", "US dollars, as in the original workbook"),
        ("Times", "Nairobi time (UTC+3)"),
        ("Note", "This file is a copy. Make changes in Northstar, not here. Contains client data: "
                 "store and share it under CRAG's data protection rules."),
    ]


def _scope_text():
    u = current_user
    if u.role == UserRole.MANAGEMENT:
        return "All deals (management)"
    if u.role == UserRole.SOLUTION_SPECIALIST and u.specialist:
        return "Deals in your solution areas: " + ", ".join(sorted(a.name for a in u.specialist.areas))
    if u.role == UserRole.ACCOUNT_MANAGER:
        return "Your own deals as account manager"
    return "No deals"


@export_bp.route("/export/opportunities.xlsx")
@login_required
def opportunities():
    _require_member()
    query, stage, area = filtered_opportunities(current_user, request.args)
    deals = query.all()
    ids = [d.id for d in deals]
    latest = _latest_by_type(ids)
    nxt = _next_planned(ids)
    logged = {}
    for (opp_id,) in (ActivityLog.query.filter(ActivityLog.opportunity_id.in_(ids),
                                               ActivityLog.activity_type != ActivityType.STAGE_CHANGE)
                      .with_entities(ActivityLog.opportunity_id) if ids else []):
        logged[opp_id] = logged.get(opp_id, 0) + 1

    deal_rows = []
    for d in deals:
        got = latest.get(d.id, {})
        last_type, last_when = max(got.items(), key=lambda kv: kv[1], default=(None, None))
        plan = nxt.get(d.id)
        deal_rows.append([
            d.account.name, d.account_manager_name, d.solution_area.name, d.specialist.full_name,
            d.target_stream.code if d.target_stream else None, d.deal_stage.value,
            d.current_activity.value if d.current_activity else None,
            d.legacy_activity_count, logged.get(d.id, 0),
            d.description, d.use_cases, d.products, d.quantity_raw,
            float(d.profit) if d.profit is not None else None, float(d.revenue) if d.revenue is not None else None,
            d.expected_close, d.quarter,
            last_type.label if last_type else None, to_local(last_when),
            *[to_local(got.get(t)) for t in KEY_TYPES],
            plan.activity_type.label if plan else None, plan.planned_for if plan else None,
            to_local(d.created_at), to_local(d.updated_at), d.id,
            url_for("views.opportunity_detail", opp_id=d.id, _external=True),
        ])

    entries = (ActivityLog.query.filter(ActivityLog.opportunity_id.in_(ids))
               .order_by(ActivityLog.completed_at.desc()).all() if ids else [])
    tasks = scoped_tasks(current_user).all()
    task_rows = [[t.title, t.assigned_to.display_name, t.created_by.display_name, t.status.value, t.priority.value,
                  t.due_date, t.account.name if t.account else None, to_local(t.created_at),
                  to_local(t.completed_at), t.opportunity_id]
                 for t in tasks]

    filters = ", ".join(f for f in [f"stage = {stage}" if stage else "",
                                    f"area id = {area}" if area else ""] if f)
    data = build_workbook(
        [SheetSpec("Opportunities", DEAL_COLUMNS, deal_rows),
         SheetSpec("Activities", ACTIVITY_COLUMNS, _activity_rows(entries)),
         SheetSpec("Tasks", TASK_COLUMNS, task_rows)],
        _about("Northstar deals", _scope_text(), filters,
               [("Deals", len(deal_rows)), ("Activities", len(entries)), ("Tasks", len(task_rows))]))
    return _send(data, "deals", len(deal_rows))


@export_bp.route("/export/activity.xlsx")
@login_required
def activity():
    require_management()
    query, f = activity_filters(request.args)
    entries = query.all()
    spec = db.session.get(Specialist, f["spec_id"]) if f["spec_id"] else None
    filters = ", ".join(x for x in [
        f"activity = {ActivityType(f['atype']).label}" if f["atype"] else "",
        f"specialist = {spec.full_name}" if spec else "",
        f"from {f['start']:%d %b %Y}" if f["start"] else "", f"to {f['end']:%d %b %Y}" if f["end"] else ""] if x)
    data = build_workbook([SheetSpec("Activities", ACTIVITY_COLUMNS, _activity_rows(entries))],
                          _about("Northstar activity", "All deals (management)", filters,
                                 [("Activities", len(entries))]))
    return _send(data, "activity", len(entries))
