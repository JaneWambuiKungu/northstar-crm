"""
Admin screen: the one place a Management user assigns a brand-new login's
role and links them to their Specialist/AccountManager record. Deliberately
manual (per Stage 2 of the build log: inferring role from an Entra group
name could be wrong) — but still a UI now, not a raw database update.
"""
from flask import Blueprint, render_template, request, redirect, url_for, abort
from flask_login import login_required, current_user

from app.models import db, User, UserRole, Specialist, AccountManager

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _require_management():
    if current_user.role != UserRole.MANAGEMENT:
        abort(403)


@admin_bp.route("/users")
@login_required
def users():
    _require_management()
    all_users = User.query.order_by(User.role, User.display_name).all()
    specialists = Specialist.query.order_by(Specialist.full_name).all()
    account_managers = AccountManager.query.order_by(AccountManager.canonical_name).all()
    return render_template(
        "admin/users.html",
        users=all_users,
        specialists=specialists,
        account_managers=account_managers,
        roles=UserRole,
    )


@admin_bp.route("/users/<int:user_id>/assign", methods=["POST"])
@login_required
def assign(user_id):
    _require_management()
    user = User.query.get_or_404(user_id)

    role = request.form.get("role")
    try:
        user.role = UserRole(role)
    except ValueError:
        abort(400, description="Unknown role")

    user.specialist_id = request.form.get("specialist_id") or None
    user.account_manager_id = request.form.get("account_manager_id") or None

    # Guard against assigning a role without the link it needs — a specialist
    # with no Specialist row, or an AM with no AccountManager row, would see
    # nothing (safe, per tests/test_rbac.py) but that's a silent dead end,
    # not what the admin meant to do.
    if user.role == UserRole.SOLUTION_SPECIALIST and not user.specialist_id:
        abort(400, description="A Solution Specialist must be linked to a Specialist record")
    if user.role == UserRole.ACCOUNT_MANAGER and not user.account_manager_id:
        abort(400, description="An Account Manager must be linked to an AccountManager record")

    db.session.commit()
    return redirect(url_for("admin.users"))
