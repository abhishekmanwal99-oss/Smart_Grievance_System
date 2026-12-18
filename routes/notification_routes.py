from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from extensions import db
from models import Notification
from utils.auth_decorators import is_safe_redirect_url

notif_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notif_bp.route("/")
@login_required
def list_notifications():
    """Display all notifications for the signed-in user in IST."""
    items = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .all()
    )
    return render_template("notifications/list.html", notifications=items)


@notif_bp.route("/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_read(notif_id):
    """Mark one notification as read and jump to its complaint."""
    notif = db.session.get(Notification, notif_id)
    if not notif:
        abort(404)
    if notif.user_id != current_user.id:
        abort(403)

    notif.is_read = True
    db.session.commit()
    return redirect(url_for("complaints.detail", complaint_id=notif.complaint_id))


@notif_bp.route("/mark-all-read", methods=["POST"])
@login_required
def mark_all_read():
    """Mark all unread notifications for the current user as read."""
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update(
        {"is_read": True}
    )
    db.session.commit()
    flash("All notifications marked as read.", "info")

    next_url = request.form.get("next")
    if next_url and is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("notifications.list_notifications"))
