from flask import Blueprint, render_template
from flask_login import current_user
from models import Complaint
from utils.auth_decorators import role_required

student_bp = Blueprint("student", __name__, url_prefix="/student")


@student_bp.route("/dashboard")
@role_required("student")
def dashboard():
    """Student home dashboard showing complaint counts and recent tickets."""
    base_q = Complaint.query.filter_by(student_id=current_user.id, is_demo=False)
    stats = {
        "total": base_q.count(),
        "active": base_q.filter(Complaint.status.notin_(["Resolved", "Closed"])).count(),
        "resolved": base_q.filter_by(status="Resolved").count(),
        "closed": base_q.filter_by(status="Closed").count(),
    }
    recent_complaints = (
        base_q.order_by(Complaint.created_at.desc()).limit(5).all()
    )
    return render_template(
        "dashboards/student_dashboard.html",
        stats=stats,
        recent_complaints=recent_complaints,
    )
