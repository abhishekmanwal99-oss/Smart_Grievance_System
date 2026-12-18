from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Optional, Regexp, ValidationError
from models import User

EMAIL_REGEX = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class LoginForm(FlaskForm):
    """Login form shared by all user roles (Student, Officer, HOD, Admin)."""

    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Email address is required."),
            Regexp(EMAIL_REGEX, message="Please enter a valid email address."),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Password is required.")],
    )
    remember_me = BooleanField("Remember Me")
    submit = SubmitField("Sign In")


class StudentRegisterForm(FlaskForm):
    """Public self-registration form strictly for Students."""

    full_name = StringField(
        "Full Name",
        validators=[
            DataRequired(message="Full name is required."),
            Length(min=3, max=120, message="Name must be between 3 and 120 characters."),
        ],
    )
    email = StringField(
        "University Email",
        validators=[
            DataRequired(message="Email address is required."),
            Regexp(EMAIL_REGEX, message="Please enter a valid email address."),
            Length(max=120),
        ],
    )
    phone = StringField(
        "Mobile Number",
        validators=[
            DataRequired(message="Mobile number is required."),
            Regexp(r"^\d{10}$", message="Enter a valid 10-digit mobile number."),
        ],
    )
    identifier = StringField(
        "Roll No. / Student ID",
        validators=[
            DataRequired(message="Student Roll No. or ID is required."),
            Length(min=3, max=50, message="Roll No. must be between 3 and 50 characters."),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Password is required."),
            Length(min=6, message="Password must be at least 6 characters long."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords do not match."),
        ],
    )
    submit = SubmitField("Create Student Account")

    def validate_email(self, field):
        normalized = field.data.strip().lower()
        if User.query.filter_by(email=normalized).first():
            raise ValidationError("An account with this email already exists.")


class CreateStaffForm(FlaskForm):
    """Admin-only form to create Department Officer or HOD accounts."""

    full_name = StringField(
        "Full Name",
        validators=[
            DataRequired(message="Full name is required."),
            Length(min=3, max=120, message="Name must be between 3 and 120 characters."),
        ],
    )
    email = StringField(
        "Staff Email",
        validators=[
            DataRequired(message="Email address is required."),
            Regexp(EMAIL_REGEX, message="Please enter a valid email address."),
            Length(max=120),
        ],
    )
    phone = StringField(
        "Mobile Number",
        validators=[
            Optional(),
            Regexp(r"^(\d{10})?$", message="Enter a valid 10-digit mobile number."),
        ],
    )
    identifier = StringField(
        "Employee ID",
        validators=[
            DataRequired(message="Employee ID is required."),
            Length(min=2, max=50, message="Employee ID must be between 2 and 50 characters."),
        ],
    )
    role = SelectField(
        "Staff Role",
        choices=[
            ("officer", "Department Officer"),
            ("hod", "Head of Department (HOD)"),
        ],
        validators=[DataRequired(message="Please select a staff role.")],
    )
    department_id = SelectField(
        "Department",
        coerce=int,
        validators=[DataRequired(message="Please select a department.")],
    )
    password = PasswordField(
        "Temporary Password",
        validators=[
            DataRequired(message="Password is required."),
            Length(min=6, message="Password must be at least 6 characters long."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm the password."),
            EqualTo("password", message="Passwords do not match."),
        ],
    )
    submit = SubmitField("Create Staff Account")

    def validate_email(self, field):
        normalized = field.data.strip().lower()
        if User.query.filter_by(email=normalized).first():
            raise ValidationError("An account with this email already exists.")
