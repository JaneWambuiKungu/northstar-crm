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
from flask import abort

from app.models import Account, Opportunity, Task, UserRole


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
        abort(403)


# --- Editing -----------------------------------------------------------------
# Decided with Jane (2026-12-10): specialists AND account managers can create
# and edit deals, within exactly what they can see. Management can edit
# everything. A pending (unassigned) or deactivated user can edit nothing.

EDITING_ROLES = {UserRole.MANAGEMENT, UserRole.SOLUTION_SPECIALIST, UserRole.ACCOUNT_MANAGER}


def can_edit_opportunity(user, opportunity):
    return bool(user.is_active) and user.role in EDITING_ROLES and can_view_opportunity(user, opportunity)


def require_can_edit(user, opportunity):
    if not can_view_opportunity(user, opportunity):
        abort(403)
    if not can_edit_opportunity(user, opportunity):
        abort(403)


# --- Administration ------------------------------------------------------------

def require_admin(user):
    """Admin screens: only users with the admin permission, whatever their role."""
    if not (user.is_authenticated and user.is_active and user.is_admin):
        abort(403)


# --- Tasks ---------------------------------------------------------------------

def scoped_tasks(user):
    """Management sees every task. Everyone else sees tasks assigned to them
    or that they created (so an AM can follow up on what they handed out)."""
    query = Task.query
    if not user.is_active or user.role == UserRole.PENDING:
        return query.filter(False)
    if user.role == UserRole.MANAGEMENT:
        return query
    return query.filter((Task.assigned_to_user_id == user.id) | (Task.created_by_user_id == user.id))



def can_view_task(user, task):
    """Same rule as scoped_tasks, for one task."""
    if not user.is_active or user.role == UserRole.PENDING:
        return False
    if user.role == UserRole.MANAGEMENT:
        return True
    return user.id in (task.assigned_to_user_id, task.created_by_user_id)


def require_can_view_task(user, task):
    if not can_view_task(user, task):
        abort(404)  # don't confirm that someone else's task exists


def can_edit_task(user, task):
    """Whoever can see a task can update it: the person doing it, the
    person who handed it out, and management."""
    return can_view_task(user, task)


def can_be_assigned(user, task_opportunity=None):
    """A task can go to any active, approved person. If it is about a deal,
    that person must be able to see the deal, or the task would leak it."""
    if not user.is_active or user.role == UserRole.PENDING:
        return False
    return task_opportunity is None or can_view_opportunity(user, task_opportunity)

# --- Accounts ------------------------------------------------------------------

def scoped_accounts(user):
    """Management sees every customer. Everyone else sees the customers that
    have at least one deal they can see, so Mary never learns that a
    customer exists only on Ted's Security list."""
    if user.role == UserRole.MANAGEMENT:
        return Account.query
    visible = scoped_opportunities(user).with_entities(Opportunity.account_id)
    return Account.query.filter(Account.id.in_(visible))


def can_manage_accounts(user):
    """Renaming and merging customers changes what everyone sees, so it is
    kept to management."""
    return bool(user.is_active) and user.role == UserRole.MANAGEMENT
