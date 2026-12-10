"""
Data entry: create and edit deals, manage customers, plan and complete
activities, and search. Every write here:
  1. checks the user's rights in app/rbac.py,
  2. validates the input on the server (app/forms.py),
  3. is recorded automatically in field_change (app/audit.py),
  4. never moves a deal's stage without an activity_log row.
"""
from datetime import datetime, timezone

from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import login_required, current_user
from sqlalchemy import or_

from app.forms import (
    OpportunityForm, AccountForm, MergeAccountForm, PlannedActivityForm, CompletePlannedForm,
)
from app.models import (
    db, Opportunity, Account, AccountManager, Specialist, SolutionArea, TargetStream,
    DealStage, ActivityType, ActivityLog, PlannedActivity, UserRole,
)
from app.naming import account_key
from app.rbac import (
    scoped_opportunities, scoped_accounts, can_view_opportunity, require_can_edit,
    require_can_view, can_manage_accounts, EDITING_ROLES,
)

records_bp = Blueprint("records", __name__)


# --- helpers -------------------------------------------------------------------

def _require_editor():
    if not (current_user.is_active and current_user.role in EDITING_ROLES):
        abort(403)


def _fill_choices(form, opp=None):
    """Offer only what this user may choose, so the form can't be used to
    create a deal the user could not see afterwards."""
    user = current_user
    if user.role == UserRole.SOLUTION_SPECIALIST:
        areas = sorted(user.specialist.areas, key=lambda a: a.name) if user.specialist else []
        specialists = [user.specialist] if user.specialist else []
        if opp is not None and opp.specialist not in specialists:
            specialists.append(opp.specialist)  # keep the current owner selectable
    else:
        areas = SolutionArea.query.order_by(SolutionArea.name).all()
        specialists = Specialist.query.order_by(Specialist.full_name).all()

    if user.role == UserRole.ACCOUNT_MANAGER:
        ams = [(user.account_manager.id, user.account_manager.canonical_name)] if user.account_manager else []
    else:
        ams = [(None, "Unassigned")] + [
            (a.id, a.canonical_name) for a in AccountManager.query.order_by(AccountManager.canonical_name)]

    form.solution_area_id.choices = [(a.id, a.name) for a in areas]
    form.specialist_id.choices = [(s.id, s.full_name) for s in specialists]
    form.account_manager_id.choices = ams
    form.target_stream_id.choices = [(None, "Not set")] + [
        (t.id, f"{t.code}: {t.name}") for t in TargetStream.query.order_by(TargetStream.code)]
    form._specialist_areas = {s.id: {a.id for a in s.areas} for s in specialists}


def _find_or_create_account(name):
    key = account_key(name)
    for account in Account.query.all():
        if account_key(account.name) == key or key in {account_key(a) for a in (account.raw_aliases or [])}:
            return account, False
    account = Account(name=name.strip(), raw_aliases=[])
    db.session.add(account)
    db.session.flush()
    return account, True


def _apply(form, opp):
    """Copy the validated form onto the deal. Returns the previous stage."""
    previous_stage = opp.deal_stage
    with db.session.no_autoflush:
        account, created = _find_or_create_account(form.account_name.data)
    opp.account_id = account.id
    opp.solution_area_id = form.solution_area_id.data
    opp.specialist_id = form.specialist_id.data
    opp.account_manager_id = form.account_manager_id.data
    opp.target_stream_id = form.target_stream_id.data
    opp.deal_stage = DealStage(form.deal_stage.data)
    opp.description = form.description.data or None
    opp.use_cases = form.use_cases.data or None
    opp.products = form.products.data or None
    raw = (form.quantity_raw.data or "").strip()
    opp.quantity_raw = raw or None
    digits = raw.split()[0] if raw else ""
    opp.quantity_numeric = int(digits) if digits.lstrip("-").isdigit() else None
    opp.revenue = form.revenue.data
    opp.profit = form.profit.data
    opp.expected_close = form.expected_close.data
    opp.quarter = form.quarter.data or None
    if created:
        flash(f'New customer "{account.name}" added.')
    return previous_stage


def _log_stage_change(opp, previous_stage, how):
    if previous_stage is not None and previous_stage != opp.deal_stage:
        db.session.add(ActivityLog(
            opportunity_id=opp.id, activity_type=ActivityType.STAGE_CHANGE,
            deal_stage_at_time=opp.deal_stage, completed_at=datetime.now(timezone.utc),
            completed_by_user_id=current_user.id,
            notes=f"Moved {previous_stage.value} → {opp.deal_stage.value} {how}",
        ))


def _keeps_access(opp):
    """Refuse an edit that would hide the deal from the person making it
    (for example an AM handing their deal to another AM)."""
    return can_view_opportunity(current_user, opp)


# --- deals ---------------------------------------------------------------------

@records_bp.route("/opportunities/new", methods=["GET", "POST"])
@login_required
def new_opportunity():
    _require_editor()
    form = OpportunityForm()
    _fill_choices(form)
    if request.method == "GET":
        if request.args.get("account"):
            form.account_name.data = request.args["account"]
        if current_user.role == UserRole.ACCOUNT_MANAGER and current_user.account_manager:
            form.account_manager_id.data = current_user.account_manager_id
    if form.validate_on_submit():
        opp = Opportunity(created_by_user_id=current_user.id)
        _apply(form, opp)          # fill it in first...
        db.session.add(opp)        # ...then add it, so a half-filled deal is never flushed
        db.session.flush()
        if not _keeps_access(opp):
            db.session.rollback()
            flash("You would not be able to see this deal after saving it. Check the area and account manager.")
            return render_template("opportunities/form.html", form=form, opportunity=None, accounts=_account_names()), 400
        db.session.commit()
        flash("Deal created.")
        return redirect(url_for("views.opportunity_detail", opp_id=opp.id))
    status = 400 if request.method == "POST" else 200
    return render_template("opportunities/form.html", form=form, opportunity=None, accounts=_account_names()), status


@records_bp.route("/opportunities/<int:opp_id>/edit", methods=["GET", "POST"])
@login_required
def edit_opportunity(opp_id):
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_edit(current_user, opp)
    form = OpportunityForm(obj=opp)
    _fill_choices(form, opp)
    if request.method == "GET":
        form.account_name.data = opp.account.name
        form.deal_stage.data = opp.deal_stage.value
        form.quarter.data = opp.quarter or ""
    if form.validate_on_submit():
        previous_stage = _apply(form, opp)
        if not _keeps_access(opp):
            db.session.rollback()
            flash("You would lose access to this deal with these changes, so nothing was saved.")
            return render_template("opportunities/form.html", form=form, opportunity=opp, accounts=_account_names()), 400
        db.session.flush()
        _log_stage_change(opp, previous_stage, "in the edit form")
        db.session.commit()
        flash("Changes saved.")
        return redirect(url_for("views.opportunity_detail", opp_id=opp.id))
    status = 400 if request.method == "POST" else 200
    return render_template("opportunities/form.html", form=form, opportunity=opp, accounts=_account_names()), status


def _account_names():
    return [a.name for a in scoped_accounts(current_user).order_by(Account.name)]


# --- planned activities ----------------------------------------------------------

@records_bp.route("/opportunities/<int:opp_id>/planned", methods=["POST"])
@login_required
def add_planned(opp_id):
    opp = db.get_or_404(Opportunity, opp_id)
    require_can_edit(current_user, opp)
    form = PlannedActivityForm()
    if not form.validate_on_submit():
        flash("Could not plan the activity: " + "; ".join(e for errs in form.errors.values() for e in errs))
        return redirect(url_for("views.opportunity_detail", opp_id=opp.id))
    db.session.add(PlannedActivity(
        opportunity_id=opp.id, activity_type=ActivityType(form.activity_type.data),
        planned_for=form.planned_for.data, notes=form.notes.data or None,
        owner_user_id=current_user.id, created_by_user_id=current_user.id))
    db.session.commit()
    flash(f"{form.activity_type.data} planned for {form.planned_for.data:%d %b %Y}.")
    return redirect(url_for("views.opportunity_detail", opp_id=opp.id))


@records_bp.route("/planned/<int:plan_id>/complete", methods=["POST"])
@login_required
def complete_planned(plan_id):
    plan = db.get_or_404(PlannedActivity, plan_id)
    require_can_edit(current_user, plan.opportunity)
    form = CompletePlannedForm()
    if not form.validate_on_submit() or not plan.is_open:
        abort(400)
    now = datetime.now(timezone.utc)
    log = ActivityLog(
        opportunity_id=plan.opportunity_id, activity_type=plan.activity_type,
        deal_stage_at_time=plan.opportunity.deal_stage, completed_at=now,
        completed_by_user_id=current_user.id,
        notes=form.notes.data or plan.notes)
    db.session.add(log)
    db.session.flush()
    plan.completed_log_id = log.id
    plan.opportunity.current_activity = plan.activity_type
    db.session.commit()
    flash(f"{plan.activity_type.value} marked done.")
    return redirect(url_for("views.opportunity_detail", opp_id=plan.opportunity_id))


@records_bp.route("/planned/<int:plan_id>/cancel", methods=["POST"])
@login_required
def cancel_planned(plan_id):
    plan = db.get_or_404(PlannedActivity, plan_id)
    require_can_edit(current_user, plan.opportunity)
    form = CompletePlannedForm()
    if not form.validate_on_submit() or not plan.is_open:
        abort(400)
    plan.cancelled_at = datetime.now(timezone.utc)
    db.session.commit()
    flash("Planned activity cancelled.")
    return redirect(url_for("views.opportunity_detail", opp_id=plan.opportunity_id))


# --- customers -------------------------------------------------------------------

@records_bp.route("/accounts")
@login_required
def accounts():
    q = (request.args.get("q") or "").strip()
    query = scoped_accounts(current_user)
    if q:
        query = query.filter(Account.name.ilike(f"%{q}%"))
    visible = scoped_opportunities(current_user).subquery()
    counts = dict(
        db.session.query(visible.c.account_id, db.func.count())
        .group_by(visible.c.account_id).all())
    rows = [(a, counts.get(a.id, 0)) for a in query.order_by(Account.name).all()]
    return render_template("accounts/list.html", rows=rows, q=q,
                           can_manage=can_manage_accounts(current_user))


@records_bp.route("/accounts/<int:account_id>")
@login_required
def account_detail(account_id):
    account = scoped_accounts(current_user).filter(Account.id == account_id).first_or_404()
    deals = (scoped_opportunities(current_user).filter(Opportunity.account_id == account.id)
             .order_by(Opportunity.updated_at.desc()).all())
    merge_form = None
    if can_manage_accounts(current_user):
        merge_form = MergeAccountForm()
        merge_form.merge_into_id.choices = [
            (a.id, a.name) for a in Account.query.filter(Account.id != account.id).order_by(Account.name)]
    return render_template("accounts/detail.html", account=account, deals=deals,
                           can_manage=can_manage_accounts(current_user),
                           can_add=current_user.role in EDITING_ROLES,
                           rename_form=AccountForm(obj=account), merge_form=merge_form)


@records_bp.route("/accounts/<int:account_id>/rename", methods=["POST"])
@login_required
def rename_account(account_id):
    if not can_manage_accounts(current_user):
        abort(403)
    account = db.get_or_404(Account, account_id)
    form = AccountForm()
    if not form.validate_on_submit():
        abort(400)
    new_name = form.name.data.strip()
    clash = Account.query.filter(Account.id != account.id, Account.name == new_name).first()
    if clash:
        flash(f'"{new_name}" already exists. Use Merge instead.')
        return redirect(url_for("records.account_detail", account_id=account.id))
    if account.name not in (account.raw_aliases or []):
        account.raw_aliases = (account.raw_aliases or []) + [account.name]
    account.name = new_name
    db.session.commit()
    flash("Customer renamed.")
    return redirect(url_for("records.account_detail", account_id=account.id))


@records_bp.route("/accounts/<int:account_id>/merge", methods=["POST"])
@login_required
def merge_account(account_id):
    """Move every deal and task from this customer to another, keep this
    name as an alias there, then remove this duplicate."""
    if not can_manage_accounts(current_user):
        abort(403)
    source = db.get_or_404(Account, account_id)
    form = MergeAccountForm()
    form.merge_into_id.choices = [(a.id, a.name) for a in Account.query.filter(Account.id != source.id)]
    if not form.validate_on_submit():
        abort(400)
    target = db.get_or_404(Account, form.merge_into_id.data)
    # Move through the relationship (not just the id) so SQLAlchemy also takes
    # them out of source's collections; otherwise deleting source would blank
    # their account.
    # Setting account_id as well records the move in field_change: the audit
    # hook watches columns, and a relationship change alone fills in the
    # column only during the save, after the hook has run.
    for opp in list(source.opportunities):
        opp.account = target
        opp.account_id = target.id
    for task in list(source.tasks):
        task.account = target
        task.account_id = target.id
    target.raw_aliases = list(dict.fromkeys((target.raw_aliases or []) + [source.name] + (source.raw_aliases or [])))
    db.session.flush()
    db.session.delete(source)
    db.session.commit()
    flash(f'Merged "{source.name}" into "{target.name}".')
    return redirect(url_for("records.account_detail", account_id=target.id))


# --- search ----------------------------------------------------------------------

@records_bp.route("/search")
@login_required
def search():
    q = (request.args.get("q") or "").strip()
    deals, customers = [], []
    if len(q) >= 2:
        like = f"%{q}%"
        customers = scoped_accounts(current_user).filter(Account.name.ilike(like)).order_by(Account.name).limit(20).all()
        deals = (scoped_opportunities(current_user).join(Account)
                 .filter(or_(Account.name.ilike(like), Opportunity.description.ilike(like),
                             Opportunity.products.ilike(like), Opportunity.use_cases.ilike(like)))
                 .order_by(Opportunity.updated_at.desc()).limit(50).all())
    return render_template("search.html", q=q, deals=deals, customers=customers)
