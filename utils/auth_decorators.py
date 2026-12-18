from functools import wraps
from urllib.parse import urlparse
from flask import abort, redirect, url_for
from flask_login import current_user, login_required


DASHBOARD_ENDPOINT_BY_ROLE = {
    "student": "student.dashboard",
    "officer": "staff.officer_dashboard",
    "hod": "staff.hod_dashboard",
    "admin": "admin.dashboard",
}


def get_dashboard_url(role):
    """Return the home dashboard URL for a given user role."""
    endpoint = DASHBOARD_ENDPOINT_BY_ROLE.get(role, "auth.login")
    return url_for(endpoint)


def is_safe_redirect_url(target):
    """Ensure next= redirects stay on the same host (prevents open redirect attacks)."""
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


def role_required(*allowed_roles):
    """
    Decorator that requires an authenticated active user whose role is in allowed_roles.
    Returns HTTP 403 Forbidden if a logged-in user tries to access another role's route.
    """

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped_view(*args, **kwargs):
            if not current_user.is_active:
                abort(403)
            if current_user.role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator
