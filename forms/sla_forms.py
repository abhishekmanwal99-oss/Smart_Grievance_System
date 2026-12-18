from flask_wtf import FlaskForm
from wtforms import IntegerField, SelectField, SubmitField
from wtforms.validators import DataRequired, NumberRange


class SLAConfigUpdateForm(FlaskForm):
    """Admin form to update SLA resolution hours and warning percentage."""

    high_hours = IntegerField(
        "High Priority SLA (Hours)",
        validators=[DataRequired(), NumberRange(min=1, max=720)],
    )
    medium_hours = IntegerField(
        "Medium Priority SLA (Hours)",
        validators=[DataRequired(), NumberRange(min=1, max=720)],
    )
    low_hours = IntegerField(
        "Low Priority SLA (Hours)",
        validators=[DataRequired(), NumberRange(min=1, max=720)],
    )
    warning_percentage = IntegerField(
        "Warning Threshold (%)",
        validators=[DataRequired(), NumberRange(min=10, max=95)],
    )
    submit = SubmitField("Save SLA Rules")


class DepartmentHodWindowForm(FlaskForm):
    """Admin form to configure HOD response window per department."""

    department_id = SelectField("Department", coerce=int, validators=[DataRequired()])
    hod_response_hours = IntegerField(
        "HOD Response Period (Hours)",
        validators=[DataRequired(), NumberRange(min=1, max=720)],
    )
    submit = SubmitField("Update HOD Period")


class DemoTicketCreateForm(FlaskForm):
    """Admin-only Demo Mode form to create an isolated test complaint."""

    department_id = SelectField("Department", coerce=int, validators=[DataRequired()])
    priority = SelectField(
        "Priority",
        choices=[
            ("High", "High (24h)"),
            ("Medium", "Medium (72h)"),
            ("Low", "Low (168h)"),
        ],
        validators=[DataRequired()],
    )
    submit = SubmitField("Create Isolated Demo Ticket")
