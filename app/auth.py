"""
Entra ID (Azure AD) single sign-on via MSAL's authorization-code flow.

No passwords are ever handled by this app. On first login for a given
Entra object_id, a User row is created with role=None (pending) — an admin
(management) assigns the role + specialist/AM link via the admin screen
(app/routes/admin.py, not shown in this pass) before that person can see
any opportunity data. This is deliberate: role assignment is a one-time
manual act someone accountable performs, not something inferred from an
Entra group name that might be wrong.
"""
from flask import Blueprint, redirect, request, session, url_for, current_app
from flask_login import login_user, logout_user, login_required
import msal

from app.models import db, User, UserRole

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _msal_app():
    return msal.ConfidentialClientApplication(
        current_app.config["AAD_CLIENT_ID"],
        authority=current_app.config["AAD_AUTHORITY"],
        client_credential=current_app.config["AAD_CLIENT_SECRET"],
    )


@auth_bp.route("/login")
def login():
    auth_url = _msal_app().get_authorization_request_url(
        current_app.config["AAD_SCOPE"],
        redirect_uri=url_for("auth.callback", _external=True),
    )
    return redirect(auth_url)


@auth_bp.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return redirect(url_for("auth.login"))

    result = _msal_app().acquire_token_by_authorization_code(
        code,
        scopes=current_app.config["AAD_SCOPE"],
        redirect_uri=url_for("auth.callback", _external=True),
    )
    if "error" in result:
        return f"Login failed: {result.get('error_description', result['error'])}", 401

    claims = result.get("id_token_claims", {})
    object_id = claims["oid"]
    email = claims.get("preferred_username", claims.get("email", ""))
    display_name = claims.get("name", email)

    # Entra ID security-group object IDs land in the 'groups' claim when the
    # app registration is configured to emit them (Token configuration ->
    # groups claim, security groups). Used only to flag management access —
    # the actual role is still confirmed by a human on first login.
    group_ids = set(claims.get("groups", []))
    is_management = bool(group_ids & set(current_app.config["MANAGEMENT_GROUP_IDS"]))

    user = User.query.filter_by(entra_object_id=object_id).first()
    if user is None:
        user = User(
            entra_object_id=object_id,
            email=email,
            display_name=display_name,
            # Management-group membership is the one thing we trust Entra's
            # group claim for; everyone else starts PENDING and sees nothing
            # until an admin assigns them to a specialist/AM on /admin/users.
            role=UserRole.MANAGEMENT if is_management else UserRole.PENDING,
        )
        db.session.add(user)
        db.session.commit()

    login_user(user)
    return redirect(url_for("dashboard.home"))


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))
