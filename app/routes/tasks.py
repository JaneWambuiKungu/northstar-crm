"""
Tasks: each person's to-do list, mostly for account managers.

A task is for one person (assigned_to), was handed out by one person
(created_by), and may be about a deal. Who sees what is decided in
app/rbac.py. Every change is recorded in field_change by app/audit.py, and
created_at / completed_at give the exact time a task was set and finished.
"""
from datetime import timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import login_required, current_user
from sqlalchemy import case, or_

from app.forms import TaskForm, TaskActionForm
from app.models import db, local_today, utcnow, Task, TaskStatus, TaskPriority, User, UserRole, Opportunity
from app.rbac import (
    scoped_tasks, require_can_view_task, can_be_assigned, require_can_view, can_view_opportunity,
)

tasks_bp = Blueprint("tasks", __name__)

PRIORITY_ORDER = case(
    (Task.priority == TaskPriority.HIGH, 0), (Task.priority == TaskPriority.NORMAL, 1), else_=2)


def _require_member():
    if not current_user.is_active or current_user.role == UserRole.PENDING:
        abort(403)


def _assignable_users(opportunity=None):
    users = (User.query.filter(User.is_active.is_(True), User.role != UserRole.PENDING)
             .order_by(User.display_name).all())
    return [u for u in users if can_be_assigned(u, opportunity)]


def _fill_assignees(form, opportunity=None, keep=None):
    people = _assignable_users(opportunity)
    choices = [(current_user.id, f"Me ({current_user.display_name})")] + [
        (u.id, u.display_name) for u in people if u.id != current_user.id]
    if keep is not None and keep.id not in {c[0] for c in choices}:
        choices.append((keep.id, f"{keep.display_name} (no longer eligible)"))
    form.assigned_to_user_id.choices = choices
    if form.assigned_to_user_id.data is None:
        form.assigned_to_user_id.data = current_user.id


def _check_assignee(form, opportunity, current=None):
    """Server-side check: the chosen person must be eligible. The only
    exception is keeping an existing, now-ineligible assignee unchanged."""
    person = db.session.get(User, form.assigned_to_user_id.data)
    if person is None or (person is not current and not can_be_assigned(person, opportunity)):
        form.assigned_to_user_id.errors.append(
            "This person can't take the task" + (" because they can't see this deal" if opportunity else ""))
        return None
    return person


def _bucket(task, today):
    if task.status != TaskStatus.OPEN:
        return "Finished"
    if task.due_date is None:
        return "No due date"
    if task.due_date < today:
        return "Overdue"
    if task.due_date == today:
        return "Today"
    if task.due_date <= today + timedelta(days=7):
        return "Next 7 days"
    return "Later"


BUCKETS = ["Overdue", "Today", "Next 7 days", "Later", "No due date", "Finished"]


@tasks_bp.route("/tasks")
@login_required
def task_list():
    _require_member()
    view = request.args.get("view", "mine")
    status = request.args.get("status", "open")
    person_id = request.args.get("person", type=int)
    is_mgmt = current_user.role == UserRole.MANAGEMENT

    query = scoped_tasks(current_user)
    if view == "given":
        query = query.filter(Task.created_by_user_id == current_user.id,
                             Task.assigned_to_user_id != current_user.id)
    elif view == "all" and is_mgmt:
        if person_id:
            query = query.filter(Task.assigned_to_user_id == person_id)
    else:
        view = "mine"
        query = query.filter(Task.assigned_to_user_id == current_user.id)

    if status == "open":
        query = query.filter(Task.status == TaskStatus.OPEN)
    elif status == "finished":
        query = query.filter(Task.status != TaskStatus.OPEN)
    else:
        status = "all"

    tasks = query.order_by(Task.due_date.is_(None), Task.due_date, PRIORITY_ORDER, Task.id).all()
    today = local_today()
    grouped = {b: [] for b in BUCKETS}
    for t in tasks:
        grouped[_bucket(t, today)].append(t)
    grouped["Finished"].sort(key=lambda t: t.completed_at or t.created_at, reverse=True)

    people = (User.query.filter(User.role != UserRole.PENDING).order_by(User.display_name).all()
              if is_mgmt else [])
    return render_template("tasks/list.html", grouped=grouped, view=view, status=status,
                           person_id=person_id, people=people, is_mgmt=is_mgmt,
                           action_form=TaskActionForm(), today=today, total=len(tasks))


@tasks_bp.route("/tasks/new", methods=["GET", "POST"])
@login_required
def new_task():
    _require_member()
    opp = None
    opp_id = request.values.get("opportunity_id", type=int)
    if opp_id:
        opp = db.session.get(Opportunity, opp_id) or abort(404)
        require_can_view(current_user, opp)

    form = TaskForm()
    _fill_assignees(form, opp)
    if form.validate_on_submit():
        person = _check_assignee(form, opp)
        if person is not None:
            task = Task(title=form.title.data.strip(), details=form.details.data or None,
                        priority=TaskPriority(form.priority.data), due_date=form.due_date.data,
                        assigned_to=person, created_by=current_user,
                        opportunity=opp, account=opp.account if opp else None)
            db.session.add(task)
            db.session.commit()
            flash("Task added." if person.id == current_user.id else f"Task given to {person.display_name}.")
            nxt = request.form.get("next")
            if nxt == "deal" and opp is not None:
                return redirect(url_for("views.opportunity_detail", opp_id=opp.id))
            return redirect(url_for("tasks.task_list", view="mine" if person.id == current_user.id else "given"))
    status = 400 if request.method == "POST" else 200
    return render_template("tasks/form.html", form=form, task=None, opportunity=opp), status


@tasks_bp.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
@login_required
def edit_task(task_id):
    _require_member()
    task = db.session.get(Task, task_id) or abort(404)
    require_can_view_task(current_user, task)

    form = TaskForm(obj=task)
    if request.method == "GET":
        form.priority.data = task.priority.value
    _fill_assignees(form, task.opportunity, keep=task.assigned_to)
    if form.validate_on_submit():
        person = _check_assignee(form, task.opportunity, current=task.assigned_to)
        if person is not None:
            task.title = form.title.data.strip()
            task.details = form.details.data or None
            task.priority = TaskPriority(form.priority.data)
            task.due_date = form.due_date.data
            task.assigned_to = person
            task.assigned_to_user_id = person.id  # set the column too, so the audit hook sees it
            db.session.commit()
            flash("Task saved.")
            return redirect(url_for("tasks.task_list"))
    status = 400 if request.method == "POST" else 200
    return render_template("tasks/form.html", form=form, task=task, opportunity=task.opportunity), status


def _set_status(task_id, new_status, message):
    _require_member()
    task = db.session.get(Task, task_id) or abort(404)
    require_can_view_task(current_user, task)
    if not TaskActionForm().validate_on_submit():
        abort(400)
    task.status = new_status
    task.completed_at = utcnow() if new_status == TaskStatus.DONE else None
    db.session.commit()
    flash(message)
    back = request.form.get("next")
    if back == "deal" and task.opportunity_id:
        return redirect(url_for("views.opportunity_detail", opp_id=task.opportunity_id))
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                    else url_for("tasks.task_list"))


@tasks_bp.route("/tasks/<int:task_id>/done", methods=["POST"])
@login_required
def complete_task(task_id):
    return _set_status(task_id, TaskStatus.DONE, "Task done.")


@tasks_bp.route("/tasks/<int:task_id>/cancel", methods=["POST"])
@login_required
def cancel_task(task_id):
    return _set_status(task_id, TaskStatus.CANCELLED, "Task cancelled.")


@tasks_bp.route("/tasks/<int:task_id>/reopen", methods=["POST"])
@login_required
def reopen_task(task_id):
    return _set_status(task_id, TaskStatus.OPEN, "Task reopened.")


def open_task_counts(user):
    """For the menu badge and dashboard: (open, overdue) tasks for this person."""
    if not user.is_authenticated or not user.is_active or user.role == UserRole.PENDING:
        return 0, 0
    mine = Task.query.filter(Task.assigned_to_user_id == user.id, Task.status == TaskStatus.OPEN)
    return mine.count(), mine.filter(Task.due_date < local_today()).count()
