from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from extensions import db
from forms.auth_forms import LoginForm, StudentRegisterForm
from models import User
from utils.auth_decorators import get_dashboard_url, is_safe_redirect_url

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/")
def home():
    """Redirect root URL to the user's dashboard or the login page."""
    if current_user.is_authenticated:
        return redirect(get_dashboard_url(current_user.role))
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate any user role (Student, Officer, HOD, Admin) securely."""
    if current_user.is_authenticated:
        return redirect(get_dashboard_url(current_user.role))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(form.password.data):
            flash("Invalid email address or password. Please try again.", "danger")
            return render_template("auth/login.html", form=form), 401

        if not user.is_active:
            flash(
                "Your account has been deactivated. Please contact the Administrator.",
                "danger",
            )
            return render_template("auth/login.html", form=form), 403

        login_user(user, remember=form.remember_me.data)
        flash(f"Welcome back, {user.full_name}!", "success")

        next_page = request.args.get("next")
        if next_page and is_safe_redirect_url(next_page):
            return redirect(next_page)

        return redirect(get_dashboard_url(user.role))

    return render_template("auth/login.html", form=form)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Public self-registration strictly for Student accounts."""
    if current_user.is_authenticated:
        return redirect(get_dashboard_url(current_user.role))

    form = StudentRegisterForm()
    if form.validate_on_submit():
        student = User(
            full_name=form.full_name.data.strip(),
            email=form.email.data.strip().lower(),
            phone=form.phone.data.strip(),
            identifier=form.identifier.data.strip().upper(),
            role="student",  # Strictly enforced server-side
            department_id=None,
            is_active=True,
        )
        student.set_password(form.password.data)

        db.session.add(student)
        db.session.commit()

        flash(
            "Student account created successfully! You can now sign in.",
            "success",
        )
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Log out the current user safely via POST with CSRF protection."""
    logout_user()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("auth.login"))
