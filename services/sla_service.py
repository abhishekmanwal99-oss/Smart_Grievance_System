import threading
from datetime import timedelta
from flask import current_app
from sqlalchemy.exc import IntegrityError
from extensions import db
from models import Complaint, ComplaintLog, User
from services.notification_service import notify_users
from utils.time_utils import format_ist, utc_now

# Prevents overlapping SLA runs when APScheduler and manual checks overlap
_sla_lock = threading.Lock()


def _get_department_hod_ids(department_id):
    """Return active HOD user IDs for a department."""
    return [
        u.id
        for u in User.query.filter_by(
            role="hod", department_id=department_id, is_active=True
        ).all()
    ]


def _get_active_admin_ids():
    """Return all active Admin user IDs."""
    return [
        u.id for u in User.query.filter_by(role="admin", is_active=True).all()
    ]


def _append_sla_log_idempotent(complaint, action_type, remarks, event_key, event_time):
    """Append an SLA log entry once per unique event_key."""
    if ComplaintLog.query.filter_by(event_key=event_key).first():
        return False

    log = ComplaintLog(
        complaint_id=complaint.id,
        actor_id=None,  # Automated System SLA Monitor
        sla_cycle=complaint.sla_cycle,
        action_type=action_type,
        remarks=remarks,
        event_key=event_key,
        created_at=event_time,
    )
    try:
        with db.session.begin_nested():
            db.session.add(log)
            db.session.flush()
        return True
    except IntegrityError:
        return False


def evaluate_complaint_sla(complaint, current_time=None):
    """
    Evaluate a single unresolved complaint against 75% warning, HOD escalation,
    and Admin escalation in strict chronological sequence.
    Safe to run repeatedly (idempotent) and catches up missed checks accurately.
    """
    result = {"warning": False, "hod": False, "admin": False}

    if complaint.status in ("Resolved", "Closed"):
        return result

    now = current_time or utc_now()
    cycle = complaint.sla_cycle
    dept_hod_ids = _get_department_hod_ids(complaint.department_id)

    # Stage 1: 75% SLA Warning
    if not complaint.warning_sent and now >= complaint.warning_due_at:
        event_time = complaint.warning_due_at
        event_key = f"cmp_{complaint.id}:cycle_{cycle}:sla_warning"
        complaint.warning_sent = True

        catchup_note = " (recorded during catch-up check)" if now > complaint.sla_due_at else ""
        remarks = (
            f"75% of SLA time elapsed for Cycle {cycle}{catchup_note}. "
            f"SLA deadline is {format_ist(complaint.sla_due_at)}."
        )
        _append_sla_log_idempotent(
            complaint=complaint,
            action_type="sla_warning",
            remarks=remarks,
            event_key=event_key,
            event_time=event_time,
        )

        recipients = list(dept_hod_ids)
        if complaint.assigned_officer_id:
            recipients.append(complaint.assigned_officer_id)
        notify_users(
            user_ids=recipients,
            complaint=complaint,
            title=f"SLA Warning (75%): {complaint.ticket_number}",
            message=f"{complaint.title} ({complaint.priority}) has reached 75% of its SLA window.",
            level="warning",
            event_key=event_key,
            created_at=event_time,
        )
        result["warning"] = True

    # Stage 2: Level-1 Escalation to HOD (on SLA breach)
    if complaint.escalation_level == 0 and now >= complaint.sla_due_at:
        event_time = complaint.sla_due_at
        dept = complaint.department
        hod_hours = (
            dept.hod_response_hours
            if dept and dept.hod_response_hours
            else current_app.config.get("DEFAULT_HOD_RESPONSE_HOURS", 24)
        )
        complaint.escalation_level = 1
        complaint.hod_escalated_at = event_time
        # Anchor HOD deadline to sla_due_at so missed checks catch up chronologically
        complaint.hod_due_at = event_time + timedelta(hours=hod_hours)

        event_key = f"cmp_{complaint.id}:cycle_{cycle}:escalated_hod"
        remarks = (
            f"SLA breached at {format_ist(event_time)}. Automatically escalated to HOD "
            f"({dept.name}). HOD response deadline: {format_ist(complaint.hod_due_at)}."
        )
        _append_sla_log_idempotent(
            complaint=complaint,
            action_type="escalated_hod",
            remarks=remarks,
            event_key=event_key,
            event_time=event_time,
        )

        recipients = list(dept_hod_ids)
        if complaint.assigned_officer_id:
            recipients.append(complaint.assigned_officer_id)
        notify_users(
            user_ids=recipients,
            complaint=complaint,
            title=f"Escalated to HOD: {complaint.ticket_number}",
            message=f"SLA breached for '{complaint.title}'. Escalated to Department HOD.",
            level="danger",
            event_key=event_key,
            created_at=event_time,
        )
        result["hod"] = True

    # Stage 3: Level-2 Escalation to Admin (when HOD response period expires)
    if (
        complaint.escalation_level == 1
        and complaint.hod_due_at is not None
        and now >= complaint.hod_due_at
    ):
        event_time = complaint.hod_due_at
        complaint.escalation_level = 2
        complaint.admin_escalated_at = event_time

        event_key = f"cmp_{complaint.id}:cycle_{cycle}:escalated_admin"
        remarks = (
            f"HOD response window expired at {format_ist(event_time)}. "
            "Automatically escalated to System Administrator."
        )
        _append_sla_log_idempotent(
            complaint=complaint,
            action_type="escalated_admin",
            remarks=remarks,
            event_key=event_key,
            event_time=event_time,
        )

        recipients = _get_active_admin_ids() + list(dept_hod_ids)
        notify_users(
            user_ids=recipients,
            complaint=complaint,
            title=f"Escalated to Admin: {complaint.ticket_number}",
            message=f"'{complaint.title}' remained unresolved after HOD window and escalated to Admin.",
            level="danger",
            event_key=event_key,
            created_at=event_time,
        )
        result["admin"] = True

    if any(result.values()):
        complaint.updated_at = now
        db.session.commit()

    return result


def run_sla_check(current_time=None):
    """
    Evaluate all unresolved non-demo complaints under a non-blocking thread lock.
    Returns summary counters of warnings and escalations triggered.
    """
    if not _sla_lock.acquire(blocking=False):
        return {"skipped": True, "checked": 0, "warnings": 0, "hod": 0, "admin": 0}

    summary = {"skipped": False, "checked": 0, "warnings": 0, "hod": 0, "admin": 0}
    try:
        unresolved = Complaint.query.filter(
            Complaint.status.notin_(["Resolved", "Closed"]),
            Complaint.is_demo.is_(False),
        ).all()

        for complaint in unresolved:
            summary["checked"] += 1
            res = evaluate_complaint_sla(complaint, current_time=current_time)
            if res["warning"]:
                summary["warnings"] += 1
            if res["hod"]:
                summary["hod"] += 1
            if res["admin"]:
                summary["admin"] += 1
    finally:
        _sla_lock.release()

    return summary


def _format_duration(delta):
    """Format a positive timedelta into concise human-readable hours/minutes."""
    total_seconds = max(0, int(delta.total_seconds()))
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def get_sla_status_info(complaint, reference_time=None):
    """Compute progress percentage, remaining countdown text, and badge styling for UI."""
    if complaint.status == "Closed":
        return {
            "label": "Closed",
            "badge_class": "bg-dark",
            "bar_class": "bg-secondary",
            "progress_pct": 100,
            "countdown": "Completed & Closed",
        }
    if complaint.status == "Resolved":
        return {
            "label": "Resolved",
            "badge_class": "bg-success",
            "bar_class": "bg-success",
            "progress_pct": 100,
            "countdown": "Resolved (SLA Stopped)",
        }

    now = reference_time or utc_now()
    total_seconds = max(1, (complaint.sla_due_at - complaint.cycle_started_at).total_seconds())
    elapsed_seconds = max(0, (now - complaint.cycle_started_at).total_seconds())
    progress_pct = min(100, int((elapsed_seconds / total_seconds) * 100))

    if complaint.escalation_level >= 2:
        overdue = now - complaint.sla_due_at
        return {
            "label": "Level-2: Escalated to Admin",
            "badge_class": "bg-danger",
            "bar_class": "bg-danger",
            "progress_pct": 100,
            "countdown": f"Overdue by {_format_duration(overdue)}",
        }
    if complaint.escalation_level == 1:
        overdue = now - complaint.sla_due_at
        return {
            "label": "Level-1: Escalated to HOD",
            "badge_class": "bg-danger",
            "bar_class": "bg-danger",
            "progress_pct": 100,
            "countdown": f"Overdue by {_format_duration(overdue)}",
        }

    remaining = complaint.sla_due_at - now
    if remaining.total_seconds() <= 0:
        return {
            "label": "SLA Breached (Pending Check)",
            "badge_class": "bg-danger",
            "bar_class": "bg-danger",
            "progress_pct": 100,
            "countdown": f"Overdue by {_format_duration(-remaining)}",
        }

    if complaint.warning_sent or now >= complaint.warning_due_at:
        return {
            "label": "75% SLA Warning",
            "badge_class": "bg-warning text-dark",
            "bar_class": "bg-warning",
            "progress_pct": progress_pct,
            "countdown": f"{_format_duration(remaining)} left",
        }

    return {
        "label": "On Track",
        "badge_class": "bg-success",
        "bar_class": "bg-primary",
        "progress_pct": progress_pct,
        "countdown": f"{_format_duration(remaining)} left",
    }
