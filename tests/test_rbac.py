"""
Proves the two-axis access model actually restricts data, without touching
Entra ID at all — this is the part of Option A that was the whole reason to
go custom, so it's the part that gets an automated test, not just a manual
click-through.

Run: DATABASE_URL="sqlite:////tmp/northstar_rbac_test.db" python3 -m pytest tests/test_rbac.py -v
"""
import os
import pytest

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("AAD_TENANT_ID", "")

from app import create_app
from app.models import (
    db, User, UserRole, Specialist, SpecialistSolutionArea, SolutionArea,
    AccountManager, Account, Opportunity, DealStage,
)
from app.rbac import scoped_opportunities, can_view_opportunity


@pytest.fixture
def app_ctx(tmp_path):
    # A unique on-disk sqlite file per test, not a shared ":memory:" URI —
    # Flask-SQLAlchemy can reuse a cached engine for an identical URI string
    # across the several `create_app()` calls these tests make, which bled
    # state between tests when they all used "sqlite://". A unique path per
    # test guarantees real isolation.
    db_path = tmp_path / "test.db"
    app = create_app()
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _seed(db):
    ai = SolutionArea(name="AI")
    security = SolutionArea(name="Security")
    db.session.add_all([ai, security])
    db.session.flush()

    mary = Specialist(full_name="Mary Mutiso")
    ted = Specialist(full_name="Ted Mbugua")
    db.session.add_all([mary, ted])
    db.session.flush()

    db.session.add_all([
        SpecialistSolutionArea(specialist_id=mary.id, solution_area_id=ai.id),
        SpecialistSolutionArea(specialist_id=ted.id, solution_area_id=security.id),
    ])

    am1 = AccountManager(canonical_name="Anne Njoroge")
    am2 = AccountManager(canonical_name="James Mwangi")
    db.session.add_all([am1, am2])
    db.session.flush()

    acct1 = Account(name="HELB")
    acct2 = Account(name="KPLC")
    db.session.add_all([acct1, acct2])
    db.session.flush()

    opp_ai_am1 = Opportunity(
        specialist_id=mary.id, account_manager_id=am1.id, account_id=acct1.id,
        solution_area_id=ai.id, deal_stage=DealStage.PIPELINE,
    )
    opp_security_am2 = Opportunity(
        specialist_id=ted.id, account_manager_id=am2.id, account_id=acct2.id,
        solution_area_id=security.id, deal_stage=DealStage.PIPELINE,
    )
    db.session.add_all([opp_ai_am1, opp_security_am2])
    db.session.commit()
    return mary, ted, am1, am2, opp_ai_am1, opp_security_am2


def test_specialist_sees_only_their_solution_area(app_ctx):
    mary, ted, am1, am2, opp_ai, opp_security = _seed(db)

    mary_user = User(entra_object_id="x1", email="mary@crag.co.ke", display_name="Mary",
                      role=UserRole.SOLUTION_SPECIALIST, specialist_id=mary.id)
    db.session.add(mary_user)
    db.session.commit()

    visible = scoped_opportunities(mary_user).all()
    assert visible == [opp_ai]
    assert can_view_opportunity(mary_user, opp_ai) is True
    assert can_view_opportunity(mary_user, opp_security) is False


def test_am_sees_only_their_own_accounts_regardless_of_area(app_ctx):
    mary, ted, am1, am2, opp_ai, opp_security = _seed(db)

    am_user = User(entra_object_id="x2", email="anne@crag.co.ke", display_name="Anne",
                    role=UserRole.ACCOUNT_MANAGER, account_manager_id=am1.id)
    db.session.add(am_user)
    db.session.commit()

    visible = scoped_opportunities(am_user).all()
    assert visible == [opp_ai]  # am1 owns this one, not the Security one owned by am2


def test_management_sees_everything(app_ctx):
    mary, ted, am1, am2, opp_ai, opp_security = _seed(db)

    bob = User(entra_object_id="x3", email="bob@crag.co.ke", display_name="Bob",
               role=UserRole.MANAGEMENT)
    db.session.add(bob)
    db.session.commit()

    visible = scoped_opportunities(bob).all()
    assert set(visible) == {opp_ai, opp_security}


def test_pending_role_sees_nothing(app_ctx):
    mary, ted, am1, am2, opp_ai, opp_security = _seed(db)
    # Simulates a brand-new login before an admin has assigned a role on
    # /admin/users — this is the actual default `auth.py` gives a new login.
    nobody = User(entra_object_id="x4", email="new@crag.co.ke", display_name="New",
                  role=UserRole.PENDING)
    db.session.add(nobody)
    db.session.commit()
    assert scoped_opportunities(nobody).all() == []


def test_specialist_with_no_specialist_link_sees_nothing(app_ctx):
    # Defensive case: role says specialist but the admin hasn't linked a
    # Specialist row yet — must not crash, must not leak everything.
    mary, ted, am1, am2, opp_ai, opp_security = _seed(db)
    half_set = User(entra_object_id="x5", email="half@crag.co.ke", display_name="Half",
                     role=UserRole.SOLUTION_SPECIALIST, specialist_id=None)
    db.session.add(half_set)
    db.session.commit()
    assert scoped_opportunities(half_set).all() == []
