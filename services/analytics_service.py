import csv
import io
from collections import Counter
from models import Complaint
from utils.time_utils import format_ist, ist_date_range_to_utc, utc_now


def get_filtered_complaints(department_id=None, start_date_str=None, end_date_str=None):
    """
    Return non-demo complaints filtered by optional department and IST date range.
    Raises ValueError if date strings are invalid or start_date > end_date.
    """
    try:
        start_utc, end_utc = ist_date_range_to_utc(start_date_str, end_date_str)
    except ValueError as err:
        raise ValueError("Invalid date format. Please use YYYY-MM-DD.") from err

    if start_utc and end_utc and start_utc > end_utc:
        raise ValueError("Start date cannot be later than end date.")

    query = Complaint.query.filter(Complaint.is_demo.is_(False))
    if department_id:
        query = query.filter(Complaint.department_id == department_id)
    if start_utc:
        query = query.filter(Complaint.created_at >= start_utc)
    if end_utc:
        query = query.filter(Complaint.created_at <= end_utc)

    return query.order_by(Complaint.created_at.desc()).all()


def build_analytics_payload(complaints, reference_time=None):
    """Compute KPIs and all 6 Chart.js datasets from a list of Complaint objects."""
    now = reference_time or utc_now()

    dept_counts = Counter()
    cat_counts = Counter()
    priority_counts = Counter()
    status_counts = Counter()

    sla_met = 0
    sla_breached = 0
    sla_active_on_track = 0

    esc_normal = 0
    esc_hod = 0
    esc_admin = 0

    qr_count = 0
    web_count = 0
    open_count = 0
    resolved_closed = 0

    for c in complaints:
        dept_counts[c.department.name if c.department else "Unknown"] += 1
        cat_counts[c.category.name if c.category else "Unknown"] += 1
        priority_counts[c.priority] += 1
        status_counts[c.status] += 1

        if c.submission_source == "qr":
            qr_count += 1
        else:
            web_count += 1

        if c.status in ("Resolved", "Closed"):
            resolved_closed += 1
        else:
            open_count += 1

        if c.escalation_level >= 2:
            esc_admin += 1
        elif c.escalation_level == 1:
            esc_hod += 1
        else:
            esc_normal += 1

        # SLA compliance classification
        is_breached = (
            c.escalation_level >= 1
            or (c.status in ("Resolved", "Closed") and c.resolved_at and c.resolved_at > c.sla_due_at)
            or (c.status not in ("Resolved", "Closed") and now > c.sla_due_at)
        )
        if is_breached:
            sla_breached += 1
        elif c.status in ("Resolved", "Closed"):
            sla_met += 1
        else:
            sla_active_on_track += 1

    evaluated_total = sla_met + sla_breached
    compliance_rate = round((sla_met / evaluated_total) * 100, 1) if evaluated_total > 0 else 100.0

    priority_order = ["High", "Medium", "Low"]
    status_order = ["Submitted", "Assigned", "In Progress", "Resolved", "Reopened", "Closed"]

    return {
        "kpis": {
            "total": len(complaints),
            "open_count": open_count,
            "resolved_closed": resolved_closed,
            "sla_compliance_rate": compliance_rate,
            "sla_met": sla_met,
            "sla_breached": sla_breached,
            "hod_escalated": esc_hod,
            "admin_escalated": esc_admin,
            "qr_count": qr_count,
            "web_count": web_count,
        },
        "charts": {
            "by_department": {
                "labels": list(dept_counts.keys()),
                "values": list(dept_counts.values()),
            },
            "by_category": {
                "labels": list(cat_counts.keys()),
                "values": list(cat_counts.values()),
            },
            "by_priority": {
                "labels": priority_order,
                "values": [priority_counts.get(p, 0) for p in priority_order],
            },
            "by_status": {
                "labels": status_order,
                "values": [status_counts.get(s, 0) for s in status_order],
            },
            "sla_compliance": {
                "labels": ["Met SLA", "Breached SLA", "In Progress (On Track)"],
                "values": [sla_met, sla_breached, sla_active_on_track],
            },
            "escalations": {
                "labels": ["Normal (No Escalation)", "Level-1 (HOD)", "Level-2 (Admin)"],
                "values": [esc_normal, esc_hod, esc_admin],
            },
        },
    }


def _safe_csv_cell(value):
    """Prevent spreadsheet formula injection by prefixing risky leading characters."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def generate_complaints_csv(complaints):
    """Serialize complaints into a UTF-8 CSV string with IST timestamps."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Ticket Number",
            "Title",
            "Department",
            "Category",
            "Location",
            "Priority",
            "Status",
            "Submission Source",
            "Student",
            "Assigned Officer",
            "Escalation Level",
            "Reopen Count",
            "Submitted (IST)",
            "SLA Due (IST)",
            "Resolved (IST)",
        ]
    )

    esc_labels = {0: "Normal", 1: "Level-1 (HOD)", 2: "Level-2 (Admin)"}
    for c in complaints:
        writer.writerow(
            [
                _safe_csv_cell(c.ticket_number),
                _safe_csv_cell(c.title),
                _safe_csv_cell(c.department.name if c.department else "-"),
                _safe_csv_cell(c.category.name if c.category else "-"),
                _safe_csv_cell(c.location.name if c.location else "General / Campus"),
                _safe_csv_cell(c.priority),
                _safe_csv_cell(c.status),
                _safe_csv_cell(c.submission_source.upper()),
                _safe_csv_cell(c.student.full_name if c.student else "-"),
                _safe_csv_cell(c.assigned_officer.full_name if c.assigned_officer else "Unassigned"),
                _safe_csv_cell(esc_labels.get(c.escalation_level, "Unknown")),
                c.reopen_count,
                _safe_csv_cell(format_ist(c.created_at)) if c.created_at else "",
                _safe_csv_cell(format_ist(c.sla_due_at)) if c.sla_due_at else "",
                _safe_csv_cell(format_ist(c.resolved_at)) if c.resolved_at else "",
            ]
        )

    return output.getvalue()
