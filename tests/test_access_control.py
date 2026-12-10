"""
Stage 4: every screen and every action, checked for every kind of user.

The matrix below is the access policy written as data. If anyone changes a
route or a rule so that a user can see or do more than this table says,
a test fails.
"""
import pytest
from flask_login import login_user

from app import create_app
from app.auth import resolve_user
from app.models import (
    db, User, UserRole, Specialist, SolutionArea, AccountManager, Account,
    Opportunity, DealStage, FieldChange,
)


@pytest.fixture
def world(tmp_path):
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'acl.db'}",
        "WTF_CSRF_ENABLED": False,
        "TESTING": True,
    })
    with app.app_context():
        db.create_all()
        ai, sec = SolutionArea(name="AI"), SolutionArea(name="Security")
        mary_s = Specialist(full_name="Mary Mutiso", areas=[ai])
        ted_s = Specialist(full_name="Ted Mbugua", areas=[sec])
        anne, other_am = AccountManager(canonical_name="Anne Njoroge"), AccountManager(canonical_name="James Warui")
        acct = Account(name="Example Bank")
        ai_deal = Opportunity(specialist=mary_s, account_manager=anne, account=acct,
                              solution_area=ai, deal_stage=DealStage.PIPELINE)
        sec_deal = Opportunity(specialist=ted_s, account_manager=other_am, account=acct,
                               solution_area=sec, deal_stage=DealStage.PIPELINE)
        users = {
            "bob": User(entra_object_id="o-bob", email="bob@crag", display_name="Bob",
                        role=UserRole.MANAGEMENT, is_admin=True),
            "jane_admin": User(entra_object_id="o-jane", email="jane@crag", display_name="Jane",
                               role=UserRole.PENDING, is_admin=True),
            "mary": User(entra_object_id="o-mary", email="mary@crag", display_name="Mary",
                         role=UserRole.SOLUTION_SPECIALIST, specialist=mary_s),
            "anne": User(entra_object_id="o-anne", email="anne@crag", display_name="Anne",
                         role=UserRole.ACCOUNT_MANAGER, account_manager=anne),
            "pending": User(entra_object_id="o-new", email="new@crag", display_name="New",
                            role=UserRole.PENDING),
            "left": User(entra_object_id="o-left", email="left@crag", display_name="Left",
                         role=UserRole.MANAGEMENT, is_active=False),
        }
        db.session.add_all([ai, sec, mary_s, ted_s, anne, other_am, acct, ai_deal, sec_deal, *users.values()])
        db.session.commit()
        ids = {k: u.id for k, u in users.items()}
        ids.update(ai_deal=ai_deal.id, sec_deal=sec_deal.id)
    yield app, ids


def client_for(app, user_id):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True
    return client


# (method, url template, body) -> expected status per user
OK, DENIED, REDIRECT_TO_LOGIN = 200, 403, 302
ROUTES = {
    "dashboard":        ("GET",  "/", None),
    "pipeline":         ("GET",  "/pipeline", None),
    "list":             ("GET",  "/opportunities", None),
    "ai deal page":     ("GET",  "/opportunities/{ai_deal}", None),
    "sec deal page":    ("GET",  "/opportunities/{sec_deal}", None),
    "api ai deal":      ("GET",  "/api/opportunities/{ai_deal}", None),
    "api sec deal":     ("GET",  "/api/opportunities/{sec_deal}", None),
    "log on ai deal":   ("POST", "/api/opportunities/{ai_deal}/activity", {"activity_type": "DEMOS"}),
    "move sec deal":    ("POST", "/api/opportunities/{sec_deal}/stage", {"new_deal_stage": "Focused"}),
    "admin screen":     ("GET",  "/admin/users", None),
    "my tasks":         ("GET",  "/tasks", None),
    "new task form":    ("GET",  "/tasks/new", None),
    "team view":        ("GET",  "/team", None),
    "team activity":    ("GET",  "/team/activity", None),
    "export deals":     ("GET",  "/export/opportunities.xlsx", None),
    "export activity":  ("GET",  "/export/activity.xlsx", None),
}
EXPECTED = {
    #                 bob  jane  mary  anne  pending  left(deactivated)
    "dashboard":      (OK, OK, OK, OK, OK, REDIRECT_TO_LOGIN),
    "pipeline":       (OK, OK, OK, OK, OK, REDIRECT_TO_LOGIN),
    "list":           (OK, OK, OK, OK, OK, REDIRECT_TO_LOGIN),
    "ai deal page":   (OK, DENIED, OK, OK, DENIED, REDIRECT_TO_LOGIN),
    "sec deal page":  (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "api ai deal":    (OK, DENIED, OK, OK, DENIED, REDIRECT_TO_LOGIN),
    "api sec deal":   (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "log on ai deal": (201, DENIED, 201, 201, DENIED, REDIRECT_TO_LOGIN),
    "move sec deal":  (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "admin screen":   (OK, OK, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "my tasks":       (OK, DENIED, OK, OK, DENIED, REDIRECT_TO_LOGIN),
    "new task form":  (OK, DENIED, OK, OK, DENIED, REDIRECT_TO_LOGIN),
    "team view":      (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "team activity":  (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
    "export deals":   (OK, DENIED, OK, OK, DENIED, REDIRECT_TO_LOGIN),
    "export activity": (OK, DENIED, DENIED, DENIED, DENIED, REDIRECT_TO_LOGIN),
}
WHO = ["bob", "jane_admin", "mary", "anne", "pending", "left"]


@pytest.mark.parametrize("route", list(ROUTES))
@pytest.mark.parametrize("who", WHO)
def test_access_matrix(world, route, who):
    app, ids = world
    method, url, body = ROUTES[route]
    client = client_for(app, ids[who])
    url = url.format(**ids)
    resp = client.post(url, json=body) if method == "POST" else client.get(url)
    assert resp.status_code == EXPECTED[route][WHO.index(who)], f"{who} {method} {url}"


def test_pending_and_admin_only_users_see_no_deals(world):
    app, ids = world
    for who in ("pending", "jane_admin"):
        assert client_for(app, ids[who]).get("/api/opportunities").get_json() == []


def test_admin_cannot_remove_own_admin(world):
    app, ids = world
    resp = client_for(app, ids["bob"]).post(f"/admin/users/{ids['bob']}/admin", data={"is_admin": "false"})
    assert resp.status_code == 400


def test_last_active_admin_is_protected(world):
    app, ids = world
    bob = client_for(app, ids["bob"])
    assert bob.post(f"/admin/users/{ids['jane_admin']}/admin", data={"is_admin": "false"}).status_code == 302
    jane = client_for(app, ids["jane_admin"])
    # Bob is now the only admin. Jane (no longer admin) can't act; and nobody can remove Bob's admin.
    assert jane.post(f"/admin/users/{ids['bob']}/admin", data={"is_admin": "false"}).status_code == 403
    with app.app_context():
        assert db.session.get(User, ids["bob"]).is_admin


def test_admin_grants_and_change_is_recorded(world):
    app, ids = world
    bob = client_for(app, ids["bob"])
    assert bob.post(f"/admin/users/{ids['mary']}/admin", data={"is_admin": "true"}).status_code == 302
    with app.app_context():
        change = FieldChange.query.filter_by(table_name="app_user", field_name="is_admin").one()
        assert (change.old_value, change.new_value, change.changed_by_user_id) == ("False", "True", ids["bob"])


def test_deactivated_user_is_signed_out(world):
    app, ids = world
    bob = client_for(app, ids["bob"])
    mary = client_for(app, ids["mary"])
    assert mary.get("/pipeline").status_code == 200
    assert bob.post(f"/admin/users/{ids['mary']}/active", data={"is_active": "false"}).status_code == 302
    assert mary.get("/pipeline").status_code == 302  # back to sign-in


def test_specialist_role_requires_a_specialist_link(world):
    app, ids = world
    resp = client_for(app, ids["bob"]).post(f"/admin/users/{ids['pending']}/assign",
                                             data={"role": "solution_specialist"})
    assert resp.status_code == 400


def test_added_person_gets_their_access_on_first_sign_in(world):
    app, ids = world
    bob = client_for(app, ids["bob"])
    with app.app_context():
        mary_specialist_id = db.session.get(User, ids["mary"]).specialist_id
    resp = bob.post("/admin/users/add", data={
        "display_name": "Fresiah", "email": "Fresiah@CRAG", "role": "solution_specialist",
        "specialist_id": str(mary_specialist_id)})
    assert resp.status_code == 302
    with app.app_context():
        user = resolve_user("real-entra-oid", "fresiah@crag", "Fresiah W.", is_management=False)
        assert user.entra_object_id == "real-entra-oid"
        assert user.role == UserRole.SOLUTION_SPECIALIST
        assert User.query.filter(db.func.lower(User.email) == "fresiah@crag").count() == 1


def test_unknown_person_starts_pending_and_management_group_is_honoured(world):
    app, ids = world
    with app.app_context():
        assert resolve_user("oid-x", "x@crag", "X", is_management=False).role == UserRole.PENDING
        assert resolve_user("oid-y", "y@crag", "Y", is_management=True).role == UserRole.MANAGEMENT


def test_post_without_csrf_token_is_rejected(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'csrf.db'}"})
    with app.app_context():
        db.create_all()
        bob = User(entra_object_id="o-bob", email="bob@crag", display_name="Bob",
                   role=UserRole.MANAGEMENT, is_admin=True)
        db.session.add(bob); db.session.commit()
        bob_id = bob.id
    client = client_for(app, bob_id)
    resp = client.post(f"/admin/users/{bob_id}/admin", data={"is_admin": "true"})
    assert resp.status_code == 400  # missing CSRF token


def test_edit_rule_needs_an_active_user_with_an_editing_role(world):
    from app.rbac import can_edit_opportunity, can_view_opportunity
    app, ids = world
    with app.app_context():
        deal = db.session.get(Opportunity, ids["ai_deal"])
        bob, left = db.session.get(User, ids["bob"]), db.session.get(User, ids["left"])
        assert can_edit_opportunity(bob, deal)
        assert can_view_opportunity(left, deal) and not can_edit_opportunity(left, deal)
