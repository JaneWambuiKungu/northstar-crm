"""
Management view: what each specialist is doing, account by account, and
exactly when each TOR, meeting, demo (and every other activity) was done.

Query design: instead of loading every activity row and looping in Python,
the database groups them: one row per (deal, activity type) holding the
latest completion time. That's at most deals x 11 rows, whatever the
number of activities, and it uses the uq_activity_event index.
"""
from datetime import datetime, time, timedelta, timezone

from flask import Blueprint, render_template, request, abort
from flask_login import login_required, current_user
from sqlalchemy import func

from app.models import (
    db, ActivityLog, ActivityType, DealStage, Opportunity, PlannedActivity, Specialist, SolutionArea,
    User, UserRole, local_today, LOCAL_TZ,
)

team_bp = Blueprint("team", __name__)

OPEN_STAGES = (DealStage.PIPELINE, DealStage.FOCUSED)
# The milestones management asked for first, then the rest.
KEY_TYPES = [ActivityType.TORS, ActivityType.MEETINGS, ActivityType.DEMOS,
             ActivityType.PRESENTATIONS, ActivityType.POCS]
PERIODS = {7: "7 days", 30: "30 days", 90: "90 days"}
STALE_DAYS = 30


def require_management():
    if not (current_user.is_active and current_user.role == UserRole.MANAGEMENT):
        abort(403)


def _utc_start_of_local_day(day):
    """Midnight in the office's time zone, as the naive UTC value the
    database stores."""
    return datetime.combine(day, time.min, tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)


def _latest_by_type(opp_ids):
    """{opp_id: {ActivityType: latest completed_at}} in one grouped query."""
    out = {}
    if not opp_ids:
        return out
    rows = (db.session.query(ActivityLog.opportunity_id, ActivityLog.activity_type,
                             func.max(ActivityLog.completed_at))
            .filter(ActivityLog.opportunity_id.in_(opp_ids),
                    ActivityLog.activity_type != ActivityType.STAGE_CHANGE)
            .group_by(ActivityLog.opportunity_id, ActivityLog.activity_type).all())
    for opp_id, atype, latest in rows:
        out.setdefault(opp_id, {})[atype] = latest
    return out


def _next_planned(opp_ids):
    """{opp_id: earliest open PlannedActivity}."""
    out = {}
    if not opp_ids:
        return out
    plans = (PlannedActivity.query
             .filter(PlannedActivity.opportunity_id.in_(opp_ids),
                     PlannedActivity.completed_log_id.is_(None), PlannedActivity.cancelled_at.is_(None))
             .order_by(PlannedActivity.planned_for).all())
    for p in plans:
        out.setdefault(p.opportunity_id, p)
    return out


@team_bp.route("/team")
@login_required
def overview():
    require_management()
    days = request.args.get("days", 30, type=int)
    days = days if days in PERIODS else 30
    today = local_today()
    since = _utc_start_of_local_day(today - timedelta(days=days - 1))
    stale_before = _utc_start_of_local_day(today - timedelta(days=STALE_DAYS - 1))

    specialists = Specialist.query.order_by(Specialist.full_name).all()
    open_deals = (db.session.query(Opportunity.specialist_id, func.count(Opportunity.id),
                                   func.coalesce(func.sum(Opportunity.revenue), 0))
                  .filter(Opportunity.deal_stage.in_(OPEN_STAGES)).group_by(Opportunity.specialist_id).all())
    open_deals = {sid: (n, rev) for sid, n, rev in open_deals}

    done_in_period = dict(
        db.session.query(Opportunity.specialist_id, func.count(ActivityLog.id))
        .join(ActivityLog, ActivityLog.opportunity_id == Opportunity.id)
        .filter(ActivityLog.completed_at >= since, ActivityLog.activity_type != ActivityType.STAGE_CHANGE)
        .group_by(Opportunity.specialist_id).all())

    by_type = {}
    for sid, atype, n in (db.session.query(Opportunity.specialist_id, ActivityLog.activity_type, func.count(ActivityLog.id))
                          .join(ActivityLog, ActivityLog.opportunity_id == Opportunity.id)
                          .filter(ActivityLog.completed_at >= since, ActivityLog.activity_type.in_(KEY_TYPES))
                          .group_by(Opportunity.specialist_id, ActivityLog.activity_type)):
        by_type.setdefault(sid, {})[atype] = n

    # Latest real activity per specialist: one small indexed query each
    # (there are 7 specialists; a portable "latest row per group" query
    # would be harder to read for no real gain).
    last_logs = {s.id: (ActivityLog.query.join(Opportunity)
                        .filter(Opportunity.specialist_id == s.id,
                                ActivityLog.activity_type != ActivityType.STAGE_CHANGE)
                        .order_by(ActivityLog.completed_at.desc()).first())
                 for s in specialists}

    planned_rows = (db.session.query(Opportunity.specialist_id, PlannedActivity.planned_for)
                    .join(PlannedActivity, PlannedActivity.opportunity_id == Opportunity.id)
                    .filter(PlannedActivity.completed_log_id.is_(None), PlannedActivity.cancelled_at.is_(None)).all())
    upcoming, overdue = {}, {}
    for sid, day in planned_rows:
        if day < today:
            overdue[sid] = overdue.get(sid, 0) + 1
        elif day <= today + timedelta(days=14):
            upcoming[sid] = upcoming.get(sid, 0) + 1

    # Open deals with no activity logged in the app for STALE_DAYS.
    recent_deals = (db.session.query(ActivityLog.opportunity_id)
                    .filter(ActivityLog.completed_at >= stale_before).distinct())
    stale = dict(db.session.query(Opportunity.specialist_id, func.count(Opportunity.id))
                 .filter(Opportunity.deal_stage.in_(OPEN_STAGES), Opportunity.id.not_in(recent_deals))
                 .group_by(Opportunity.specialist_id).all())

    rows = [dict(s=s, open=open_deals.get(s.id, (0, 0)), done=done_in_period.get(s.id, 0),
                 by_type=by_type.get(s.id, {}), last=last_logs.get(s.id),
                 upcoming=upcoming.get(s.id, 0), overdue=overdue.get(s.id, 0), stale=stale.get(s.id, 0))
            for s in specialists]
    return render_template("team/overview.html", rows=rows, days=days, periods=PERIODS,
                           key_types=KEY_TYPES, stale_days=STALE_DAYS)


@team_bp.route("/team/specialist/<int:specialist_id>")
@login_required
def specialist(specialist_id):
    require_management()
    spec = db.get_or_404(Specialist, specialist_id)
    show = request.args.get("show", "open")
    area_id = request.args.get("area", type=int)

    query = Opportunity.query.filter(Opportunity.specialist_id == spec.id)
    if show == "open":
        query = query.filter(Opportunity.deal_stage.in_(OPEN_STAGES))
    else:
        show = "all"
    if area_id:
        query = query.filter(Opportunity.solution_area_id == area_id)
    deals = query.all()
    ids = [d.id for d in deals]
    latest = _latest_by_type(ids)
    nxt = _next_planned(ids)

    def last_any(d):
        return max(latest.get(d.id, {}).values(), default=None)

    # Most recently worked first; never-logged deals last, biggest first.
    def sort_key(d):
        last = last_any(d)
        return (0, -last.timestamp(), 0) if last else (1, 0, -float(d.revenue or 0))
    deals.sort(key=sort_key)
    feed = (ActivityLog.query.join(Opportunity).filter(Opportunity.specialist_id == spec.id)
            .order_by(ActivityLog.completed_at.desc()).limit(30).all())
    return render_template("team/specialist.html", spec=spec, deals=deals, latest=latest, nxt=nxt,
                           last_any=last_any, key_types=KEY_TYPES, show=show, area_id=area_id,
                           areas=sorted(spec.areas, key=lambda a: a.name), feed=feed,
                           today=local_today())


def activity_filters(args):
    """Parse the activity-feed filters (shared by the screen and its Excel
    export). Bad input is a 400, not a crash."""
    atype = args.get("type") or None
    spec_id = args.get("specialist", type=int)
    try:
        start = datetime.strptime(args["from"], "%Y-%m-%d").date() if args.get("from") else None
        end = datetime.strptime(args["to"], "%Y-%m-%d").date() if args.get("to") else None
        atype_enum = ActivityType(atype) if atype else None
    except ValueError:
        abort(400)

    query = ActivityLog.query.join(Opportunity)
    if atype_enum:
        query = query.filter(ActivityLog.activity_type == atype_enum)
    if spec_id:
        query = query.filter(Opportunity.specialist_id == spec_id)
    if start:
        query = query.filter(ActivityLog.completed_at >= _utc_start_of_local_day(start))
    if end:
        query = query.filter(ActivityLog.completed_at < _utc_start_of_local_day(end + timedelta(days=1)))
    return query.order_by(ActivityLog.completed_at.desc()), dict(
        atype=atype, spec_id=spec_id, start=start, end=end)


@team_bp.route("/team/activity")
@login_required
def activity():
    """Every logged activity, filterable: "which demos happened in November?"."""
    require_management()
    query, f = activity_filters(request.args)
    total = query.count()
    entries = query.limit(500).all()
    return render_template("team/activity.html", entries=entries, total=total, types=list(ActivityType),
                           specialists=Specialist.query.order_by(Specialist.full_name).all(), **f)
