"""
Local-only sign-in for development, so the app can be run and clicked
through on a laptop before CRAG IT has registered the Entra ID app.

Safety rules (enforced in code, and tested in tests/test_dev_auth.py):
  1. The blueprint is only registered when DEV_LOGIN_ENABLED=true.
  2. The app refuses to START if DEV_LOGIN_ENABLED=true and
     FLASK_ENV=production, so it can never ship switched on by accident.
  3. It never creates users or roles: you pick one of the users that
     `flask dev-users` created in the local database.
"""
import click
from flask import Blueprint, render_template, redirect, url_for, request, abort
from flask_login import login_user

from app.models import (
    db, User, UserRole, Specialist, AccountManager,
)

dev_auth_bp = Blueprint("dev_auth", __name__, url_prefix="/dev")

DEV_OID_PREFIX = "dev-local-"


@dev_auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.session.get(User, int(request.form["user_id"]))
        if user is None or not user.entra_object_id.startswith(DEV_OID_PREFIX):
            abort(400)
        login_user(user)
        return redirect(url_for("dashboard.home"))
    users = (
        User.query.filter(User.entra_object_id.startswith(DEV_OID_PREFIX))
        .order_by(User.role, User.display_name)
        .all()
    )
    return render_template("auth/dev_login.html", users=users)


@click.command("dev-users")
def create_dev_users():
    """Create one local test user per role (run after seeding the workbook)."""
    def upsert(key, name, role, is_admin=False, **links):
        oid = f"{DEV_OID_PREFIX}{key}"
        user = User.query.filter_by(entra_object_id=oid).first()
        if user is None:
            user = User(entra_object_id=oid, email=f"{key}@dev.local",
                        display_name=name, role=role)
            db.session.add(user)
        user.display_name = name
        user.role = role
        user.is_admin = is_admin
        user.specialist_id = links.get("specialist_id")
        user.account_manager_id = links.get("account_manager_id")

    upsert("management", "Test Management user (admin, like Bob)", UserRole.MANAGEMENT, is_admin=True)
    upsert("admin-only", "Test admin with no role (like Jane before a role)", UserRole.PENDING, is_admin=True)
    for spec in Specialist.query.order_by(Specialist.full_name).all():
        key = "specialist-" + spec.full_name.lower().replace(" ", "-")
        upsert(key, f"Test specialist: {spec.full_name}",
               UserRole.SOLUTION_SPECIALIST, specialist_id=spec.id)
    am = AccountManager.query.order_by(AccountManager.canonical_name).first()
    if am:
        key = "am-" + am.canonical_name.lower().replace(" ", "-")
        upsert(key, f"Test account manager: {am.canonical_name}",
               UserRole.ACCOUNT_MANAGER, account_manager_id=am.id)
    upsert("pending", "Test new user (no role yet)", UserRole.PENDING)
    db.session.commit()
    click.echo(f"{User.query.filter(User.entra_object_id.startswith(DEV_OID_PREFIX)).count()} local test users ready.")
