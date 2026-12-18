from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from flask_login import current_user
from models import Complaint, User
from services.analytics_service import (
    build_analytics_payload,
    generate_complaints_csv,
    get_filtered_complaints,
)
from utils.auth_decorators import role_required

staff_bp = Blueprint("staff", __name__)


@staff_bp.route("/officer/dashboard")
@role_required("officer")
def officer_dashboard():
    """Department Officer dashboard showing only complaints assigned to them."""
    status_filter = request.args.get("status", "").strip()
    base_q = Complaint.query.filter_by(
        assigned_officer_id=current_user.id,
        is_demo=False,
    )

    stats = {
        "total": base_q.count(),
        "pending": base_q.filter(Complaint.status.in_(["Assigned", "Reopened"])).count(),
        "in_progress": base_q.filter_by(status="In Progress").count(),
        "resolved": base_q.filter(Complaint.status.in_(["Resolved", "Closed"])).count(),
        "warnings": base_q.filter(
            Complaint.status.notin_(["Resolved", "Closed"]),
            Complaint.warning_sent.is_(True),
        ).count(),
    }

    filtered_q = base_q
    if status_filter:
        filtered_q = filtered_q.filter_by(status=status_filter)

    assigned_complaints = filtered_q.order_by(Complaint.created_at.desc()).all()
    return render_template(
        "dashboards/officer_dashboard.html",
        stats=stats,
        complaints=assigned_complaints,
        status_filter=status_filter,
    )


@staff_bp.route("/hod/dashboard")
@role_required("hod")
def hod_dashboard():
    """Head of Department (HOD) dashboard showing complaints for their department."""
    dept_officers_count = 0
    complaints = []
    stats = {"total": 0, "unassigned": 0, "in_progress": 0, "resolved": 0, "escalated": 0}
    queue_filter = request.args.get("queue", "").strip()

    if current_user.department_id:
        dept_officers_count = User.query.filter_by(
            department_id=current_user.department_id,
            role="officer",
            is_active=True,
        ).count()

        base_q = Complaint.query.filter_by(
            department_id=current_user.department_id,
            is_demo=False,
        )
        stats = {
            "total": base_q.count(),
            "unassigned": base_q.filter(
                Complaint.assigned_officer_id.is_(None),
                Complaint.status.notin_(["Resolved", "Closed"]),
            ).count(),
            "in_progress": base_q.filter(
                Complaint.status.in_(["Assigned", "In Progress", "Reopened"])
            ).count(),
            "resolved": base_q.filter(
                Complaint.status.in_(["Resolved", "Closed"])
            ).count(),
            "escalated": base_q.filter(
                Complaint.status.notin_(["Resolved", "Closed"]),
                Complaint.escalation_level >= 1,
            ).count(),
        }

        filtered_q = base_q
        if queue_filter == "unassigned":
            filtered_q = filtered_q.filter(
                Complaint.assigned_officer_id.is_(None),
                Complaint.status.notin_(["Resolved", "Closed"]),
            )
        elif queue_filter == "escalated":
            filtered_q = filtered_q.filter(
                Complaint.status.notin_(["Resolved", "Closed"]),
                Complaint.escalation_level >= 1,
            )
        elif queue_filter == "active":
            filtered_q = filtered_q.filter(
                Complaint.status.notin_(["Resolved", "Closed"])
            )
        elif queue_filter == "resolved":
            filtered_q = filtered_q.filter(
                Complaint.status.in_(["Resolved", "Closed"])
            )

        complaints = filtered_q.order_by(Complaint.created_at.desc()).all()

    return render_template(
        "dashboards/hod_dashboard.html",
        dept_officers_count=dept_officers_count,
        stats=stats,
        complaints=complaints,
        queue_filter=queue_filter,
    )


@staff_bp.route("/hod/analytics")
@role_required("hod")
def hod_analytics():
    """Department-scoped Chart.js analytics and date-range reporting for HOD."""
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()

    if not current_user.department_id:
        complaints = []
    else:
        try:
            complaints = get_filtered_complaints(
                department_id=current_user.department_id,
                start_date_str=start_date or None,
                end_date_str=end_date or None,
            )
        except ValueError as err:
            flash(str(err), "danger")
            complaints = get_filtered_complaints(department_id=current_user.department_id)
            start_date = ""
            end_date = ""

    payload = build_analytics_payload(complaints)
    dept_name = current_user.department.name if current_user.department else "Assigned Department"

    return render_template(
        "analytics/report.html",
        scope_title=f"{dept_name} — Analytics & Reports",
        scope_subtitle="Department-level SLA compliance, escalations, and category insights",
        analytics=payload,
        complaints=complaints,
        departments=None,
        selected_department_id=current_user.department_id,
        start_date=start_date,
        end_date=end_date,
        export_url=url_for(
            "staff.export_hod_analytics_csv",
            start_date=start_date,
            end_date=end_date,
        ),
        reset_url=url_for("staff.hod_analytics"),
    )


@staff_bp.route("/hod/analytics/export-csv")
@role_required("hod")
def export_hod_analytics_csv():
    """Export filtered department complaints as CSV strictly for the HOD's department."""
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()

    if not current_user.department_id:
        complaints = []
    else:
        try:
            complaints = get_filtered_complaints(
                department_id=current_user.department_id,
                start_date_str=start_date or None,
                end_date_str=end_date or None,
            )
        except ValueError as err:
            flash(str(err), "danger")
            return redirect(url_for("staff.hod_analytics"))

    csv_data = generate_complaints_csv(complaints)
    dept_code = current_user.department.code.lower() if current_user.department else "dept"
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=grievance_report_{dept_code}.csv"
        },
    )
