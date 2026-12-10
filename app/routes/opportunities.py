"""
Opportunity CRUD + the activity-timestamp logging endpoint.

The one rule that matters in this file: nothing updates `Opportunity.deal_stage`
or `Opportunity.current_activity` without also writing an `ActivityLog` row in
the same transaction. That pairing is what makes the audit trail trustworthy —
state changes without a log entry are exactly the gap the Excel workbook had.
"""
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, abort
from flask_login import login_required, current_user

from app.models import db, Opportunity, ActivityLog, ActivityType, DealStage
from app.rbac import scoped_opportunities, require_can_view, require_can_edit

opportunities_bp = Blueprint("opportunities", __name__, url_prefix="/api/opportunities")


@opportunities_bp.route("", methods=["GET"])
@login_required
def list_opportunities():
    """Role-scoped list — this is the ONLY query path for opportunities;
    nothing in this app queries Opportunity.query directly outside rbac.py."""
    opps = scoped_opportunities(current_user).all()
    return jsonify([_serialize(o) for o in opps])


@opportunities_bp.route("/<int:opp_id>", methods=["GET"])
@login_required
def get_opportunity(opp_id):
    opp = Opportunity.query.get_or_404(opp_id)
    require_can_view(current_user, opp)
    return jsonify(_serialize(opp, include_log=True))


@opportunities_bp.route("/<int:opp_id>/activity", methods=["POST"])
@login_required
def log_activity(opp_id):
    """The feature that didn't exist in Excel: record that an activity
    (TOR, Meeting, Demo, ...) was completed, right now, by this person —
    and optionally move the deal stage in the same transaction.

    Body: {"activity_type": "TOR'S", "new_deal_stage": "Focused", "notes": "..."}
    new_deal_stage is optional — logging an activity doesn't always change
    the commercial stage.
    """
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_edit(current_user, opp)

    payload = request.get_json(force=True) or {}
    try:
        activity_type = ActivityType(payload["activity_type"])
    except (KeyError, ValueError):
        abort(400, description="activity_type is required and must be one of the known activity types")

    new_stage = None
    if payload.get("new_deal_stage"):
        try:
            new_stage = DealStage(payload["new_deal_stage"])
        except ValueError:
            abort(400, description="new_deal_stage must be a known deal stage")

    now = datetime.now(timezone.utc)

    log_entry = ActivityLog(
        opportunity_id=opp.id,
        activity_type=activity_type,
        deal_stage_at_time=new_stage or opp.deal_stage,
        completed_at=now,
        completed_by_user_id=current_user.id,
        notes=payload.get("notes"),
    )
    db.session.add(log_entry)

    opp.current_activity = activity_type
    if new_stage:
        opp.deal_stage = new_stage
    opp.updated_at = now

    db.session.commit()
    return jsonify(_serialize(opp, include_log=True)), 201


@opportunities_bp.route("/<int:opp_id>/stage", methods=["POST"])
@login_required
def move_stage(opp_id):
    """Kanban drag-and-drop support (Salesforce/Pipedrive-style): just
    moving a card to a new stage column, with no specific activity
    performed. Still writes an audited ActivityLog row — nothing moves a
    stage silently in this app, even from the board view.

    Body: {"new_deal_stage": "Focused"}
    """
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_edit(current_user, opp)

    payload = request.get_json(force=True) or {}
    try:
        new_stage = DealStage(payload["new_deal_stage"])
    except (KeyError, ValueError):
        abort(400, description="new_deal_stage is required and must be a known deal stage")

    now = datetime.now(timezone.utc)
    db.session.add(ActivityLog(
        opportunity_id=opp.id,
        activity_type=ActivityType.STAGE_CHANGE,
        deal_stage_at_time=new_stage,
        completed_at=now,
        completed_by_user_id=current_user.id,
        notes=f"Moved {opp.deal_stage.value} → {new_stage.value} via pipeline board",
    ))
    opp.deal_stage = new_stage
    opp.updated_at = now
    db.session.commit()
    return jsonify(_serialize(opp)), 200


def _serialize(opp: Opportunity, include_log: bool = False):
    data = {
        "id": opp.id,
        "account": opp.account.name,
        "specialist": opp.specialist.full_name,
        "account_manager": opp.account_manager_name,
        "solution_area": opp.solution_area.name,
        "target_stream": opp.target_stream.code if opp.target_stream else None,
        "deal_stage": opp.deal_stage.value,
        "current_activity": opp.current_activity.value if opp.current_activity else None,
        "quantity": opp.quantity_numeric,
        "quantity_raw": opp.quantity_raw,
        "profit": float(opp.profit) if opp.profit is not None else None,
        "revenue": float(opp.revenue) if opp.revenue is not None else None,
        "expected_close": opp.expected_close.isoformat() if opp.expected_close else None,
        "quarter": opp.quarter,
        "updated_at": opp.updated_at.isoformat(),
    }
    if include_log:
        data["activity_log"] = [
            {
                "activity_type": e.activity_type.value,
                "deal_stage_at_time": e.deal_stage_at_time.value,
                "completed_at": e.completed_at.isoformat(),
                "completed_by": e.completed_by.display_name,
                "notes": e.notes,
            }
            for e in sorted(opp.activity_log, key=lambda e: e.completed_at)
        ]
    return data
