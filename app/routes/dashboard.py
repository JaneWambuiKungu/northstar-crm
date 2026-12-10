"""
Role-scoped dashboards. Same `scoped_opportunities()` filter as the API —
the dashboard is not a separate access path, it's the same data through
the same gate, which is the whole point of having one filter function.
"""
from flask import Blueprint, render_template
from flask_login import login_required, current_user
from sqlalchemy import func

from app.models import ActivityLog
from app.rbac import scoped_opportunities

from app.models import Task, TaskStatus
from app.routes.tasks import open_task_counts

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@login_required
def home():
    opps = scoped_opportunities(current_user).all()

    total_revenue = sum(float(o.revenue or 0) for o in opps)
    by_stage = {}
    for o in opps:
        by_stage.setdefault(o.deal_stage.value, 0)
        by_stage[o.deal_stage.value] += 1

    # "Management wants to see exactly when each specialist completed
    # their last TOR/Meeting/Demo for an account" — this is that view.
    recent_activity = (
        ActivityLog.query.join(ActivityLog.opportunity)
        .filter(ActivityLog.opportunity.has(id=ActivityLog.opportunity_id))
        .order_by(ActivityLog.completed_at.desc())
        .limit(50)
        .all()
    )
    # Scope recent_activity to what this user can see, same rule as everywhere else.
    visible_opp_ids = {o.id for o in opps}
    recent_activity = [a for a in recent_activity if a.opportunity_id in visible_opp_ids]

    my_tasks = (Task.query.filter(Task.assigned_to_user_id == current_user.id, Task.status == TaskStatus.OPEN)
                .order_by(Task.due_date.is_(None), Task.due_date).limit(5).all())
    open_tasks, overdue_tasks = open_task_counts(current_user)

    return render_template(
        "dashboard/home.html",
        my_tasks=my_tasks, open_tasks=open_tasks, overdue_tasks=overdue_tasks,
        opportunities=opps,
        total_revenue=total_revenue,
        by_stage=by_stage,
        recent_activity=recent_activity,
        role=current_user.role.value,
    )
