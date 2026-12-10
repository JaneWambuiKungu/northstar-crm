"""
Entra ID (Azure AD) single sign-on via MSAL's authorization-code flow.

No passwords are ever handled by this app. On first login for a given
Entra object_id, a User row is created with role=None (pending) — an admin
(management) assigns the role + specialist/AM link via the admin screen
(app/routes/admin.py) before that person can see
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
    # initiate_auth_code_flow adds a random `state` and `nonce` and a PKCE
    # code challenge, and remembers them in the session. The callback then
    # refuses any response that doesn't match, which blocks login-CSRF and
    # replayed or intercepted codes.
    flow = _msal_app().initiate_auth_code_flow(
        current_app.config["AAD_SCOPE"],
        redirect_uri=url_for("auth.callback", _external=True),
    )
    session["auth_flow"] = flow
    return redirect(flow["auth_uri"])


@auth_bp.route("/callback")
def callback():
    flow = session.pop("auth_flow", None)
    if not flow:
        return redirect(url_for("auth.login"))
    try:
        result = _msal_app().acquire_token_by_auth_code_flow(flow, request.args.to_dict())
    except ValueError:  # state mismatch: not a response to our own request
        return "Sign-in could not be verified. Please try again.", 400
    if "error" in result:
        return f"Login failed: {result.get('error_description', result['error'])}", 401

    claims = result.get("id_token_claims", {})
    # Entra ID security-group object IDs land in the 'groups' claim when the
    # app registration is configured to emit them (Token configuration ->
    # groups claim, security groups). Used only to flag management access.
    group_ids = set(claims.get("groups", []))
    user = resolve_user(
        object_id=claims["oid"],
        email=claims.get("preferred_username", claims.get("email", "")),
        display_name=claims.get("name"),
        is_management=bool(group_ids & set(current_app.config["MANAGEMENT_GROUP_IDS"])),
    )
    if not user.is_active:
        return "Your Northstar access has been switched off. Contact an admin.", 403
    login_user(user)
    return redirect(url_for("dashboard.home"))


def resolve_user(object_id, email, display_name, is_management):
    """Find or create the Northstar user for a verified Microsoft sign-in.

    1. Known Entra object id: that user (the id never changes, emails can).
    2. An admin added this email before first sign-in: claim that row,
       keeping the role and admin rights the admin chose.
    3. Otherwise a new user: Management if in the management group, else
       Pending (sees nothing until an admin assigns a role).
    """
    display_name = display_name or email
    user = User.query.filter_by(entra_object_id=object_id).first()
    if user is not None:
        return user

    if email:
        invited = User.query.filter(
            db.func.lower(User.email) == email.lower(),
            User.entra_object_id.startswith("invite:"),
        ).first()
        if invited is not None:
            invited.entra_object_id = object_id
            if invited.display_name == invited.email:
                invited.display_name = display_name
            if is_management and invited.role == UserRole.PENDING:
                invited.role = UserRole.MANAGEMENT
            db.session.commit()
            return invited

    user = User(
        entra_object_id=object_id,
        email=email,
        display_name=display_name,
        role=UserRole.MANAGEMENT if is_management else UserRole.PENDING,
    )
    db.session.add(user)
    db.session.commit()
    return user


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))
