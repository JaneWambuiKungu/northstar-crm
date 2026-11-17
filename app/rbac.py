"""
The two-axis access model, enforced once, here, and reused everywhere.

Axis 1 (Solution Area): a solution specialist sees only opportunities whose
solution_area is one of the areas their Specialist row is granted
(SpecialistSolutionArea) — Mary -> AI, Ted -> Security, etc.

Axis 2 (per-AM ownership): an account manager sees only opportunities where
they are the account_manager, regardless of solution area.

Management (Bob + leadership): no filter, sees everything on both axes.

Every other part of the app calls `scoped_opportunities(current_user)`
instead of `Opportunity.query` directly — that is the enforcement point.
Never filter in the template or in JS; filter in the query.
"""
from app.models import Opportunity, UserRole


def scoped_opportunities(user):
    query = Opportunity.query

    if user.role == UserRole.MANAGEMENT:
        return query

    if user.role == UserRole.SOLUTION_SPECIALIST:
        area_ids = [a.id for a in user.specialist.areas] if user.specialist else []
        return query.filter(Opportunity.solution_area_id.in_(area_ids))

    if user.role == UserRole.ACCOUNT_MANAGER:
        return query.filter(Opportunity.account_manager_id == user.account_manager_id)

    # No recognized role yet (pending first-login assignment): see nothing.
    return query.filter(False)


def can_view_opportunity(user, opportunity):
    if user.role == UserRole.MANAGEMENT:
        return True
    if user.role == UserRole.SOLUTION_SPECIALIST:
        area_ids = {a.id for a in user.specialist.areas} if user.specialist else set()
        return opportunity.solution_area_id in area_ids
    if user.role == UserRole.ACCOUNT_MANAGER:
        return opportunity.account_manager_id == user.account_manager_id
    return False


def require_can_view(user, opportunity):
    """Raises if the given user is not allowed to see this opportunity.
    Call this in every single-record view/edit route, not just in list
    views — a leaked record id in a URL must not bypass the filter."""
    if not can_view_opportunity(user, opportunity):
        from flask import abort
        abort(403)
