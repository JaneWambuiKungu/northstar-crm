"""
HTML page routes. The JSON API (routes/opportunities.py) is the data layer;
these just render pages that call it with fetch(). Same `scoped_opportunities`
filter underneath either way.
"""
from flask import Blueprint, render_template, abort
from flask_login import login_required, current_user

from app.models import db, Opportunity, DealStage, ActivityType
from app.rbac import scoped_opportunities, require_can_view, can_edit_opportunity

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


@views_bp.route("/opportunities")
@login_required
def opportunities_list():
    opps = scoped_opportunities(current_user).order_by(Opportunity.updated_at.desc()).all()
    return render_template("opportunities/list.html", opportunities=opps)


@views_bp.route("/opportunities/<int:opp_id>")
@login_required
def opportunity_detail(opp_id):
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_view(current_user, opp)
    timeline = sorted(opp.activity_log, key=lambda e: e.completed_at, reverse=True)
    return render_template(
        "opportunities/detail.html",
        opportunity=opp,
        timeline=timeline,
        activity_types=[a for a in ActivityType if a != ActivityType.STAGE_CHANGE],
        stages=list(DealStage),
        can_edit=can_edit_opportunity(current_user, opp),
    )
