from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, Length, Optional


class ComplaintCreateForm(FlaskForm):
    """Form for students to submit a new grievance."""

    title = StringField(
        "Complaint Title",
        validators=[
            DataRequired(message="Please enter a short complaint title."),
            Length(min=5, max=200, message="Title must be between 5 and 200 characters."),
        ],
    )
    category_id = SelectField(
        "Issue Category",
        coerce=int,
        validators=[DataRequired(message="Please select a complaint category.")],
    )
    priority = SelectField(
        "Priority Level",
        choices=[
            ("High", "High (24 Hours SLA)"),
            ("Medium", "Medium (3 Days SLA)"),
            ("Low", "Low (7 Days SLA)"),
        ],
        validators=[DataRequired(message="Please select a priority level.")],
    )
    location_id = SelectField(
        "Campus Location",
        coerce=int,
        validators=[InputRequired(message="Please select a campus location.")],
    )
    description = TextAreaField(
        "Detailed Description",
        validators=[
            DataRequired(message="Please describe the issue in detail."),
            Length(min=10, max=2000, message="Description must be at least 10 characters."),
        ],
    )
    attachment = FileField(
        "Supporting Evidence (Optional: JPG, PNG, PDF - max 5 MB)",
        validators=[
            Optional(),
            FileAllowed(
                ["jpg", "jpeg", "png", "pdf"],
                message="Only JPG, JPEG, PNG, and PDF files are allowed.",
            ),
        ],
    )
    submit = SubmitField("Submit Complaint")


class QRComplaintCreateForm(FlaskForm):
    """
    Form for students scanning a location QR code.
    Location and department are locked on the server; only category, title,
    priority, description, and optional attachment are submitted.
    """

    title = StringField(
        "Complaint Title",
        validators=[
            DataRequired(message="Please enter a short complaint title."),
            Length(min=5, max=200, message="Title must be between 5 and 200 characters."),
        ],
    )
    category_id = SelectField(
        "Issue Category (Department Specific)",
        coerce=int,
        validators=[DataRequired(message="Please select a complaint category.")],
    )
    priority = SelectField(
        "Priority Level",
        choices=[
            ("High", "High (24 Hours SLA)"),
            ("Medium", "Medium (3 Days SLA)"),
            ("Low", "Low (7 Days SLA)"),
        ],
        validators=[DataRequired(message="Please select a priority level.")],
    )
    description = TextAreaField(
        "Detailed Description",
        validators=[
            DataRequired(message="Please describe the issue in detail."),
            Length(min=10, max=2000, message="Description must be at least 10 characters."),
        ],
    )
    attachment = FileField(
        "Photo / Evidence (Optional: JPG, PNG, PDF - max 5 MB)",
        validators=[
            Optional(),
            FileAllowed(
                ["jpg", "jpeg", "png", "pdf"],
                message="Only JPG, JPEG, PNG, and PDF files are allowed.",
            ),
        ],
    )
    submit = SubmitField("Submit QR Complaint")


class OfficerStatusUpdateForm(FlaskForm):
    """Form for Officer or HOD to advance complaint status with remarks."""

    new_status = SelectField(
        "Update Status To",
        validators=[DataRequired(message="Please choose a new status.")],
    )
    remarks = TextAreaField(
        "Action / Resolution Remarks",
        validators=[
            DataRequired(message="Please provide remarks explaining the update."),
            Length(min=5, max=1000, message="Remarks must be at least 5 characters."),
        ],
    )
    submit = SubmitField("Update Status")


class HodAssignForm(FlaskForm):
    """Form for HOD to assign or reassign a complaint to an Officer."""

    officer_id = SelectField(
        "Assign to Department Officer",
        coerce=int,
        validators=[DataRequired(message="Please select an officer.")],
    )
    remarks = StringField(
        "Assignment Note (Optional)",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Assign Officer")


class ReopenComplaintForm(FlaskForm):
    """Form for Student to reopen a Resolved complaint with a mandatory reason."""

    reopen_reason = TextAreaField(
        "Reason for Reopening",
        validators=[
            DataRequired(message="You must provide a reason to reopen a resolved complaint."),
            Length(min=10, max=1000, message="Reason must be at least 10 characters."),
        ],
    )
    submit = SubmitField("Reopen Complaint")


class CloseComplaintForm(FlaskForm):
    """Form for Student to confirm resolution and close the complaint."""

    feedback = StringField(
        "Closing Feedback (Optional)",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Accept & Close Complaint")


class CommentForm(FlaskForm):
    """Form to append a progress comment to the complaint timeline."""

    message = TextAreaField(
        "Add Comment",
        validators=[
            DataRequired(message="Comment cannot be empty."),
            Length(min=2, max=1000),
        ],
    )
    submit = SubmitField("Post Comment")
