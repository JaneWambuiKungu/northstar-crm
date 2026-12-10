"""
Admin screens: add people, assign roles, grant or remove admin, deactivate.

Who is an admin is data (User.is_admin), never code. The first admin is
granted once with `flask grant-admin <email>`; after that, admins manage
each other here. Guard rails stop an admin locking everyone out: you cannot
remove your own admin rights or deactivate yourself, and the last active
admin can never lose admin.

Every change here is recorded automatically in field_change (app/audit.py).
"""
import click
from flask import Blueprint, render_template, request, redirect, url_for, abort, flash
from flask_login import login_required, current_user

from app.models import db, User, UserRole, Specialist, AccountManager
from app.rbac import require_admin

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

INVITE_PREFIX = "invite:"


def _active_admin_count():
    return User.query.filter_by(is_admin=True, is_active=True).count()


@admin_bp.route("/users")
@login_required
def users():
    require_admin(current_user)
    return render_template(
        "admin/users.html",
        users=User.query.order_by(User.is_active.desc(), User.role, User.display_name).all(),
        specialists=Specialist.query.order_by(Specialist.full_name).all(),
        account_managers=AccountManager.query.order_by(AccountManager.canonical_name).all(),
        roles=UserRole,
        invite_prefix=INVITE_PREFIX,
    )


def _apply_role(user, form):
    try:
        user.role = UserRole(form.get("role"))
    except ValueError:
        abort(400, description="Unknown role")
    user.specialist_id = int(form["specialist_id"]) if form.get("specialist_id") else None
    user.account_manager_id = int(form["account_manager_id"]) if form.get("account_manager_id") else None
    # A specialist with no Specialist link, or an AM with no AM link, would see
    # nothing: safe, but not what the admin meant. Refuse instead.
    if user.role == UserRole.SOLUTION_SPECIALIST and not user.specialist_id:
        abort(400, description="A Solution Specialist must be linked to a specialist")
    if user.role == UserRole.ACCOUNT_MANAGER and not user.account_manager_id:
        abort(400, description="An Account Manager must be linked to an account manager")
    if user.role != UserRole.SOLUTION_SPECIALIST:
        user.specialist_id = None
    if user.role != UserRole.ACCOUNT_MANAGER:
        user.account_manager_id = None


@admin_bp.route("/users/<int:user_id>/assign", methods=["POST"])
@login_required
def assign(user_id):
    require_admin(current_user)
    user = db.get_or_404(User, user_id)
    _apply_role(user, request.form)
    db.session.commit()
    flash(f"Saved {user.display_name}.")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/add", methods=["POST"])
@login_required
def add_user():
    """Add a person before they first sign in, so they see the right data
    from their very first login. Matched to their Microsoft account by email."""
    require_admin(current_user)
    email = (request.form.get("email") or "").strip().lower()
    name = (request.form.get("display_name") or "").strip()
    if "@" not in email or not name:
        abort(400, description="A name and a valid email address are required")
    if User.query.filter(db.func.lower(User.email) == email).first():
        abort(400, description="Someone with that email already exists")
    user = User(entra_object_id=f"{INVITE_PREFIX}{email}", email=email,
                display_name=name, role=UserRole.PENDING)
    _apply_role(user, request.form)
    db.session.add(user)
    db.session.commit()
    flash(f"Added {name}. They get this access when they first sign in.")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/admin", methods=["POST"])
@login_required
def set_admin(user_id):
    require_admin(current_user)
    user = db.get_or_404(User, user_id)
    make_admin = request.form.get("is_admin") == "true"
    if not make_admin:
        if user.id == current_user.id:
            abort(400, description="You cannot remove your own admin rights. Ask another admin.")
        if user.is_admin and user.is_active and _active_admin_count() <= 1:
            abort(400, description="There must always be at least one active admin.")
    user.is_admin = make_admin
    db.session.commit()
    flash(f"{user.display_name} is {'now' if make_admin else 'no longer'} an admin.")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/active", methods=["POST"])
@login_required
def set_active(user_id):
    """Deactivate someone who has left: they can no longer sign in, but
    everything they did stays in the history."""
    require_admin(current_user)
    user = db.get_or_404(User, user_id)
    activate = request.form.get("is_active") == "true"
    if not activate:
        if user.id == current_user.id:
            abort(400, description="You cannot deactivate yourself.")
        if user.is_admin and user.is_active and _active_admin_count() <= 1:
            abort(400, description="You cannot deactivate the last active admin.")
    user.is_active = activate
    db.session.commit()
    flash(f"{user.display_name} {'reactivated' if activate else 'deactivated'}.")
    return redirect(url_for("admin.users"))


@click.command("grant-admin")
@click.argument("email")
def grant_admin_command(email):
    """Give admin rights to the person with this email (first-time setup).

    If they have not signed in yet, they are added as a pending user who
    becomes admin on first sign-in."""
    email = email.strip().lower()
    user = User.query.filter(db.func.lower(User.email) == email).first()
    if user is None:
        user = User(entra_object_id=f"{INVITE_PREFIX}{email}", email=email,
                    display_name=email, role=UserRole.PENDING)
        db.session.add(user)
    user.is_admin = True
    user.is_active = True
    db.session.commit()
    click.echo(f"{email} is an admin.")
