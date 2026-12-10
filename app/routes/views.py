"""
HTML page routes. The JSON API (routes/opportunities.py) is the data layer;
these just render pages that call it with fetch(). Same `scoped_opportunities`
filter underneath either way.
"""
from flask import Blueprint, render_template, abort, request
from flask_login import login_required, current_user

from sqlalchemy import case

from app.models import (
    db, Opportunity, DealStage, ActivityType, FieldChange, PlannedActivity, SolutionArea, Task, TaskStatus,
)
from app.rbac import scoped_opportunities, scoped_tasks, require_can_view, can_edit_opportunity, EDITING_ROLES
from app.forms import PlannedActivityForm, CompletePlannedForm, TaskActionForm

views_bp = Blueprint("views", __name__)


@views_bp.route("/pipeline")
@login_required
def pipeline():
    """The Kanban board — the single most-requested CRM pattern across
    Salesforce, Pipedrive, HubSpot and Zoho: one column per Deal Stage,
    drag a card to move it, everything else as a secondary view."""
    opps = scoped_opportunities(current_user).all()
    columns = {stage: [] for stage in DealStage}
    for o in opps:
        columns[o.deal_stage].append(o)
    return render_template("opportunities/pipeline.html", columns=columns, stages=list(DealStage))


def filtered_opportunities(user, args):
    """The deal list's filters, shared with its Excel export so the file
    always matches the screen."""
    query = scoped_opportunities(user)
    stage = args.get("stage") or ""
    area = args.get("area", type=int)
    if stage in {s.value for s in DealStage}:
        query = query.filter(Opportunity.deal_stage == DealStage(stage))
    else:
        stage = ""
    if area:
        query = query.filter(Opportunity.solution_area_id == area)
    return query.order_by(Opportunity.updated_at.desc()), stage, area


@views_bp.route("/opportunities")
@login_required
def opportunities_list():
    query, stage, area = filtered_opportunities(current_user, request.args)
    opps = query.all()
    visible_areas = (SolutionArea.query
                     .filter(SolutionArea.id.in_(scoped_opportunities(current_user)
                                                 .with_entities(Opportunity.solution_area_id)))
                     .order_by(SolutionArea.name).all())
    return render_template("opportunities/list.html", opportunities=opps, stages=list(DealStage),
                           areas=visible_areas, stage=stage, area=area,
                           can_add=current_user.role in EDITING_ROLES)


@views_bp.route("/opportunities/<int:opp_id>")
@login_required
def opportunity_detail(opp_id):
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_view(current_user, opp)
    timeline = sorted(opp.activity_log, key=lambda e: e.completed_at, reverse=True)
    planned = (PlannedActivity.query.filter_by(opportunity_id=opp.id)
               .filter(PlannedActivity.completed_log_id.is_(None), PlannedActivity.cancelled_at.is_(None))
               .order_by(PlannedActivity.planned_for).all())
    deal_tasks = (scoped_tasks(current_user).filter(Task.opportunity_id == opp.id)
                  .order_by(case((Task.status == TaskStatus.OPEN, 0), else_=1), Task.due_date.is_(None), Task.due_date).limit(20).all())
    history = (FieldChange.query.filter_by(table_name="opportunity", record_id=opp.id)
               .order_by(FieldChange.changed_at.desc()).limit(50).all())
    return render_template(
        "opportunities/detail.html",
        opportunity=opp,
        timeline=timeline,
        activity_types=[a for a in ActivityType if a != ActivityType.STAGE_CHANGE],
        stages=list(DealStage),
        can_edit=can_edit_opportunity(current_user, opp),
        planned=planned,
        history=history,
        plan_form=PlannedActivityForm(),
        done_form=CompletePlannedForm(),
        deal_tasks=deal_tasks,
        task_action_form=TaskActionForm(),
    )
