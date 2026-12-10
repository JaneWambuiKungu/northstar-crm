"""
Data-entry forms. Each form validates on the SERVER: the browser's checks
(required, number boxes) are a convenience for the user, never a security
measure, because anyone can send any request without using our page.

Choices (which areas, specialists, AMs a person may pick) are filled per
request from the signed-in user's access, see app/routes/records.py.
"""
from decimal import Decimal

from flask_wtf import FlaskForm
from wtforms import (
    StringField, TextAreaField, SelectField, DecimalField, DateField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional, ValidationError

from app.models import DealStage, ActivityType, TaskPriority

QUARTERS = [("", "Not set"), ("Q1", "Q1"), ("Q2", "Q2"), ("Q3", "Q3"), ("Q4", "Q4")]
LOGGABLE_ACTIVITIES = [(a.value, a.value) for a in ActivityType if a != ActivityType.STAGE_CHANGE]


def _int_or_none(value):
    return int(value) if value not in (None, "", "None") else None


class OpportunityForm(FlaskForm):
    account_name = StringField(
        "Account", validators=[DataRequired(message="Type the customer's name"), Length(max=255)],
        description="Start typing to pick an existing customer, or type a new name to add one")
    solution_area_id = SelectField("Solution area", coerce=int, validators=[DataRequired()])
    specialist_id = SelectField("Solution specialist", coerce=int, validators=[DataRequired()])
    account_manager_id = SelectField("Account manager", coerce=_int_or_none, validate_choice=True)
    deal_stage = SelectField("Deal stage", choices=[(s.value, s.value) for s in DealStage])
    target_stream_id = SelectField("Target stream", coerce=_int_or_none)
    description = TextAreaField("Description", validators=[Optional(), Length(max=5000)])
    use_cases = TextAreaField("Use cases", validators=[Optional(), Length(max=5000)])
    products = StringField("Products", validators=[Optional(), Length(max=255)])
    quantity_raw = StringField("Quantity", validators=[Optional(), Length(max=64)],
                               description='A number, or a number with units, e.g. "8 servers"')
    revenue = DecimalField("Revenue", places=2, validators=[Optional(), NumberRange(min=Decimal("0"))])
    profit = DecimalField("Profit", places=2, validators=[Optional()])
    expected_close = DateField("Expected close", validators=[Optional()])
    quarter = SelectField("Quarter", choices=QUARTERS, validators=[Optional()])

    def validate_specialist_id(self, field):
        allowed_areas = getattr(self, "_specialist_areas", {}).get(field.data)
        if allowed_areas is not None and self.solution_area_id.data not in allowed_areas:
            raise ValidationError("This specialist does not cover the chosen solution area")


class AccountForm(FlaskForm):
    name = StringField("Customer name", validators=[DataRequired(), Length(max=255)])


class MergeAccountForm(FlaskForm):
    merge_into_id = SelectField("Merge into", coerce=int, validators=[DataRequired()])


class PlannedActivityForm(FlaskForm):
    activity_type = SelectField("Activity", choices=LOGGABLE_ACTIVITIES)
    planned_for = DateField("Planned for", validators=[DataRequired(message="Pick a date")])
    notes = TextAreaField("Notes", validators=[Optional(), Length(max=2000)])


class CompletePlannedForm(FlaskForm):
    notes = TextAreaField("What happened", validators=[Optional(), Length(max=2000)])


class TaskForm(FlaskForm):
    title = StringField("Task", validators=[DataRequired(message="Say what needs doing"), Length(max=255)],
                        description='e.g. "Send revised quote to Equity"')
    details = TextAreaField("Details", validators=[Optional(), Length(max=5000)])
    assigned_to_user_id = SelectField("For", coerce=int)
    priority = SelectField("Priority", choices=[(p.value, p.value) for p in TaskPriority],
                           default=TaskPriority.NORMAL.value)
    due_date = DateField("Due", validators=[Optional()])


class TaskActionForm(FlaskForm):
    """Empty form: carries only the CSRF token for Done/Reopen/Cancel buttons."""
