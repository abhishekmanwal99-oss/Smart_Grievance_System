import os
import uuid
from datetime import timedelta
from flask import current_app
from sqlalchemy import func
from werkzeug.utils import secure_filename
from extensions import db
from models import Category, Complaint, ComplaintLog, SLAConfig, User
from services.notification_service import notify_users
from utils.time_utils import utc_now

VALID_PRIORITIES = {"High", "Medium", "Low"}


def generate_ticket_number():
    """Generate a unique human-readable ticket number like CMP-2026-0001."""
    year = utc_now().year
    prefix = f"CMP-{year}-"
    existing_count = Complaint.query.filter(
        Complaint.ticket_number.like(f"{prefix}%")
    ).count()
    seq = existing_count + 1
    while True:
        candidate = f"{prefix}{seq:04d}"
        if not Complaint.query.filter_by(ticket_number=candidate).first():
            return candidate
        seq += 1


def save_attachment(file_storage):
    """
    Validate and securely store an uploaded attachment inside UPLOAD_FOLDER.
    Returns the stored filename (not full path) or None if no file was uploaded.
    """
    if not file_storage or not file_storage.filename:
        return None

    original_name = secure_filename(file_storage.filename)
    if "." not in original_name:
        raise ValueError("Uploaded file must have a valid extension.")

    ext = original_name.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_EXTENSIONS", {"png", "jpg", "jpeg", "pdf"})
    if ext not in allowed:
        raise ValueError("Invalid file type. Allowed types: PNG, JPG, JPEG, PDF.")

    unique_name = f"{uuid.uuid4().hex}_{original_name}"
    upload_folder = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_folder, exist_ok=True)
    save_path = os.path.join(upload_folder, unique_name)
    file_storage.save(save_path)
    return unique_name


def calculate_sla_windows(priority, start_time):
    """Compute warning_due_at (75%) and sla_due_at from SLAConfig or defaults."""
    sla_cfg = SLAConfig.query.filter_by(priority=priority).first()
    if sla_cfg:
        resolution_hours = sla_cfg.resolution_hours
        warning_pct = sla_cfg.warning_percentage
    else:
        resolution_hours = current_app.config["DEFAULT_SLA_HOURS"].get(priority, 72)
        warning_pct = current_app.config.get("SLA_WARNING_PERCENTAGE", 75)

    sla_due_at = start_time + timedelta(hours=resolution_hours)
    warning_due_at = start_time + timedelta(hours=(resolution_hours * warning_pct) / 100.0)
    return warning_due_at, sla_due_at


def find_best_officer(department_id):
    """
    Select the active officer in the department with the fewest open complaints.
    Returns None if no active officer exists for that department.
    """
    officers = (
        User.query.filter_by(role="officer", department_id=department_id, is_active=True)
        .order_by(User.id.asc())
        .all()
    )
    if not officers:
        return None

    active_counts = dict(
        db.session.query(Complaint.assigned_officer_id, func.count(Complaint.id))
        .filter(
            Complaint.assigned_officer_id.isnot(None),
            Complaint.is_demo.is_(False),
            Complaint.status.notin_(["Resolved", "Closed"]),
        )
        .group_by(Complaint.assigned_officer_id)
        .all()
    )

    return min(officers, key=lambda officer: (active_counts.get(officer.id, 0), officer.id))


def create_complaint(
    student,
    category,
    title,
    description,
    priority,
    location=None,
    attachment_filename=None,
    submission_source="web",
):
    """
    Create a complaint, auto-route department from category, auto-assign officer
    if available, initialize SLA deadlines, and append initial audit log entries.
    """
    if priority not in VALID_PRIORITIES:
        priority = category.default_priority

    now_utc = utc_now()
    warning_due_at, sla_due_at = calculate_sla_windows(priority, now_utc)
    officer = find_best_officer(category.department_id)

    initial_status = "Assigned" if officer else "Submitted"

    complaint = Complaint(
        ticket_number=generate_ticket_number(),
        student_id=student.id,
        department_id=category.department_id,
        category_id=category.id,
        location_id=location.id if location else None,
        assigned_officer_id=officer.id if officer else None,
        title=title.strip(),
        description=description.strip(),
        priority=priority,
        status=initial_status,
        submission_source=submission_source,
        attachment_path=attachment_filename,
        is_demo=False,
        sla_cycle=1,
        reopen_count=0,
        created_at=now_utc,
        updated_at=now_utc,
        cycle_started_at=now_utc,
        warning_due_at=warning_due_at,
        sla_due_at=sla_due_at,
    )
    db.session.add(complaint)
    db.session.flush()

    created_log = ComplaintLog(
        complaint_id=complaint.id,
        actor_id=student.id,
        sla_cycle=1,
        action_type="created",
        remarks=(
            f"Complaint submitted via {submission_source.upper()} and routed to "
            f"{category.department.name} ({priority} priority)."
        ),
        created_at=now_utc,
    )
    db.session.add(created_log)

    if officer:
        routing_log = ComplaintLog(
            complaint_id=complaint.id,
            actor_id=None,  # System action
            sla_cycle=1,
            action_type="assigned",
            remarks=(
                f"Auto-assigned to Officer {officer.full_name} "
                f"({officer.identifier or officer.email})."
            ),
            created_at=now_utc,
        )
    else:
        routing_log = ComplaintLog(
            complaint_id=complaint.id,
            actor_id=None,
            sla_cycle=1,
            action_type="queued_hod",
            remarks=(
                f"No active officer available in {category.department.name}; "
                "placed in HOD unassigned queue."
            ),
            created_at=now_utc,
        )
    db.session.add(routing_log)
    db.session.flush()

    if officer:
        notify_users(
            [officer.id],
            complaint,
            title=f"New Assignment: {complaint.ticket_number}",
            message=f"{complaint.title} ({priority} priority) was assigned to you.",
            level="info",
        )
    else:
        hod_ids = [
            u.id
            for u in User.query.filter_by(
                role="hod", department_id=category.department_id, is_active=True
            ).all()
        ]
        notify_users(
            hod_ids,
            complaint,
            title=f"Unassigned Ticket: {complaint.ticket_number}",
            message=f"{complaint.title} placed in {category.department.name} HOD queue.",
            level="info",
        )

    db.session.commit()
    return complaint


def assign_complaint_by_hod(complaint, officer, hod_user, remarks=""):
    """Allow HOD to assign or reassign a department complaint to an active officer."""
    if officer.role != "officer" or not officer.is_active:
        raise ValueError("Selected user is not an active officer.")
    if officer.department_id != complaint.department_id:
        raise ValueError("Officer does not belong to this complaint's department.")
    if complaint.status in ("Resolved", "Closed"):
        raise ValueError("Cannot assign a complaint that is already Resolved or Closed.")

    complaint.assigned_officer_id = officer.id
    if complaint.status in ("Submitted", "Reopened"):
        complaint.status = "Assigned"
    complaint.updated_at = utc_now()

    note = f"Assigned to Officer {officer.full_name} by HOD {hod_user.full_name}."
    if remarks and remarks.strip():
        note = f"{note} Note: {remarks.strip()}"

    db.session.add(
        ComplaintLog(
            complaint_id=complaint.id,
            actor_id=hod_user.id,
            sla_cycle=complaint.sla_cycle,
            action_type="assigned",
            remarks=note,
            created_at=utc_now(),
        )
    )
    notify_users(
        [officer.id],
        complaint,
        title=f"Assigned by HOD: {complaint.ticket_number}",
        message=f"HOD assigned '{complaint.title}' to you.",
        level="info",
    )
    db.session.commit()


def get_allowed_staff_transitions(current_status, role):
    """Return valid status choices for Officer/HOD updates."""
    if current_status in ("Assigned", "Reopened"):
        return [("In Progress", "In Progress"), ("Resolved", "Resolved")]
    if current_status == "In Progress":
        return [("Resolved", "Resolved")]
    if current_status == "Submitted" and role == "hod":
        return [("In Progress", "In Progress"), ("Resolved", "Resolved")]
    return []


def update_complaint_status(complaint, actor, new_status, remarks):
    """Advance complaint status (In Progress or Resolved) and append audit log."""
    allowed = {choice[0] for choice in get_allowed_staff_transitions(complaint.status, actor.role)}
    if new_status not in allowed:
        raise ValueError(f"Transition from '{complaint.status}' to '{new_status}' is not allowed.")

    now_utc = utc_now()
    old_status = complaint.status
    complaint.status = new_status
    complaint.updated_at = now_utc

    if new_status == "Resolved":
        complaint.resolved_at = now_utc
        if complaint.first_resolved_at is None:
            complaint.first_resolved_at = now_utc
        complaint.resolution_notes = remarks.strip()
        action_type = "resolved"
        log_text = f"Marked as Resolved (was {old_status}). Resolution: {remarks.strip()}"
    else:
        action_type = "status_change"
        log_text = f"Status changed from {old_status} to {new_status}. Remarks: {remarks.strip()}"

    db.session.add(
        ComplaintLog(
            complaint_id=complaint.id,
            actor_id=actor.id,
            sla_cycle=complaint.sla_cycle,
            action_type=action_type,
            remarks=log_text,
            created_at=now_utc,
        )
    )
    if new_status == "Resolved":
        notify_users(
            [complaint.student_id],
            complaint,
            title=f"Complaint Resolved: {complaint.ticket_number}",
            message=f"'{complaint.title}' has been marked Resolved. Please review and close or reopen.",
            level="info",
        )
    db.session.commit()


def close_complaint_by_student(complaint, student, feedback=""):
    """Allow the owning student to accept resolution and close the complaint."""
    if complaint.student_id != student.id:
        raise PermissionError("Only the complaint owner can close this complaint.")
    if complaint.status != "Resolved":
        raise ValueError("Only Resolved complaints can be closed.")

    now_utc = utc_now()
    complaint.status = "Closed"
    complaint.updated_at = now_utc

    remarks = "Student confirmed resolution and closed the complaint."
    if feedback and feedback.strip():
        remarks = f"{remarks} Feedback: {feedback.strip()}"

    db.session.add(
        ComplaintLog(
            complaint_id=complaint.id,
            actor_id=student.id,
            sla_cycle=complaint.sla_cycle,
            action_type="closed",
            remarks=remarks,
            created_at=now_utc,
        )
    )
    db.session.commit()


def reopen_complaint_by_student(complaint, student, reopen_reason):
    """
    Reopen a Resolved complaint while preserving all previous logs, created_at,
    and first_resolved_at. Starts a fresh SLA cycle for the new fix attempt.
    """
    if complaint.student_id != student.id:
        raise PermissionError("Only the complaint owner can reopen this complaint.")
    if complaint.status != "Resolved":
        raise ValueError("Only Resolved complaints can be reopened.")
    if not reopen_reason or len(reopen_reason.strip()) < 10:
        raise ValueError("Please provide a detailed reason (at least 10 characters) to reopen.")

    now_utc = utc_now()
    previous_cycle = complaint.sla_cycle

    # 1. Append reopen event under the completed cycle first (audit preservation)
    db.session.add(
        ComplaintLog(
            complaint_id=complaint.id,
            actor_id=student.id,
            sla_cycle=previous_cycle,
            action_type="reopened",
            remarks=f"Reopened by student (Cycle {previous_cycle} -> {previous_cycle + 1}). Reason: {reopen_reason.strip()}",
            created_at=now_utc,
        )
    )

    # 2. Increment cycle and initialize fresh SLA window without erasing historical dates
    new_cycle = previous_cycle + 1
    warning_due_at, sla_due_at = calculate_sla_windows(complaint.priority, now_utc)

    complaint.sla_cycle = new_cycle
    complaint.reopen_count += 1
    complaint.status = "Reopened"
    complaint.cycle_started_at = now_utc
    complaint.resolved_at = None
    complaint.updated_at = now_utc
    complaint.warning_due_at = warning_due_at
    complaint.sla_due_at = sla_due_at
    complaint.warning_sent = False
    complaint.escalation_level = 0
    complaint.hod_escalated_at = None
    complaint.hod_due_at = None
    complaint.admin_escalated_at = None

    hod_ids = [
        u.id
        for u in User.query.filter_by(
            role="hod", department_id=complaint.department_id, is_active=True
        ).all()
    ]
    if complaint.assigned_officer_id:
        hod_ids.append(complaint.assigned_officer_id)
    notify_users(
        hod_ids,
        complaint,
        title=f"Complaint Reopened: {complaint.ticket_number}",
        message=f"Student reopened '{complaint.title}' (Cycle {new_cycle}).",
        level="warning",
    )

    db.session.commit()


def add_comment_to_complaint(complaint, actor, message):
    """Append a user comment to the complaint timeline."""
    if complaint.status == "Closed":
        raise ValueError("Cannot add comments to a Closed complaint.")

    db.session.add(
        ComplaintLog(
            complaint_id=complaint.id,
            actor_id=actor.id,
            sla_cycle=complaint.sla_cycle,
            action_type="comment",
            remarks=message.strip(),
            created_at=utc_now(),
        )
    )
    complaint.updated_at = utc_now()
    db.session.commit()


def can_user_view_complaint(user, complaint):
    """Central RBAC check for viewing a specific complaint or its attachment."""
    # Isolated Demo Mode complaints are strictly Admin-only
    if complaint.is_demo and user.role != "admin":
        return False
    if user.role == "admin":
        return True
    if user.role == "student":
        return complaint.student_id == user.id
    if user.role == "officer":
        return complaint.assigned_officer_id == user.id
    if user.role == "hod":
        return user.department_id is not None and complaint.department_id == user.department_id
    return False
