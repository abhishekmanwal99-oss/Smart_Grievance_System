from datetime import timedelta
from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user
from extensions import db
from forms.auth_forms import CreateStaffForm
from forms.qr_forms import LocationForm
from forms.sla_forms import DemoTicketCreateForm, DepartmentHodWindowForm, SLAConfigUpdateForm
from models import (
    Category,
    Complaint,
    ComplaintLog,
    Department,
    Location,
    Notification,
    SLAConfig,
    User,
)
from services.analytics_service import (
    build_analytics_payload,
    generate_complaints_csv,
    get_filtered_complaints,
)
from services.complaint_service import calculate_sla_windows, find_best_officer
from services.qr_service import (
    ensure_all_location_qrs,
    generate_qr_image,
    generate_qr_token,
    get_qr_target_url,
    regenerate_all_qr_codes,
)
from services.sla_service import evaluate_complaint_sla, run_sla_check
from utils.auth_decorators import role_required
from utils.time_utils import format_ist, utc_now

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    """System Administrator dashboard with user, department, and complaint overview."""
    stats = {
        "total_users": User.query.count(),
        "students": User.query.filter_by(role="student").count(),
        "officers": User.query.filter_by(role="officer").count(),
        "hods": User.query.filter_by(role="hod").count(),
        "departments": Department.query.count(),
        "locations": Location.query.count(),
        "total_complaints": Complaint.query.filter_by(is_demo=False).count(),
        "open_complaints": Complaint.query.filter(
            Complaint.is_demo.is_(False),
            Complaint.status.notin_(["Resolved", "Closed"]),
        ).count(),
        "sla_warnings": Complaint.query.filter(
            Complaint.is_demo.is_(False),
            Complaint.status.notin_(["Resolved", "Closed"]),
            Complaint.warning_sent.is_(True),
            Complaint.escalation_level == 0,
        ).count(),
        "escalated_hod": Complaint.query.filter(
            Complaint.is_demo.is_(False),
            Complaint.status.notin_(["Resolved", "Closed"]),
            Complaint.escalation_level == 1,
        ).count(),
        "escalated_admin": Complaint.query.filter(
            Complaint.is_demo.is_(False),
            Complaint.status.notin_(["Resolved", "Closed"]),
            Complaint.escalation_level >= 2,
        ).count(),
    }
    recent_complaints = (
        Complaint.query.filter_by(is_demo=False)
        .order_by(Complaint.created_at.desc())
        .limit(8)
        .all()
    )
    return render_template(
        "dashboards/admin_dashboard.html",
        stats=stats,
        recent_complaints=recent_complaints,
    )


@admin_bp.route("/users", methods=["GET", "POST"])
@role_required("admin")
def manage_users():
    """Admin-only page to create Officer/HOD accounts and view/toggle all users."""
    form = CreateStaffForm()
    departments = Department.query.order_by(Department.name.asc()).all()
    form.department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    if form.validate_on_submit():
        selected_role = form.role.data
        if selected_role not in ("officer", "hod"):
            flash("Invalid staff role selected.", "danger")
            return redirect(url_for("admin.manage_users"))

        department = db.session.get(Department, form.department_id.data)
        if not department:
            flash("Selected department does not exist.", "danger")
            return redirect(url_for("admin.manage_users"))

        staff_user = User(
            full_name=form.full_name.data.strip(),
            email=form.email.data.strip().lower(),
            phone=form.phone.data.strip() if form.phone.data else None,
            identifier=form.identifier.data.strip().upper(),
            role=selected_role,
            department_id=department.id,
            is_active=True,
        )
        staff_user.set_password(form.password.data)

        db.session.add(staff_user)
        db.session.commit()

        flash(
            f"{selected_role.upper()} account created for {staff_user.full_name} ({department.name}).",
            "success",
        )
        return redirect(url_for("admin.manage_users"))

    users = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin/users.html", form=form, users=users)


@admin_bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user_status(user_id):
    """Enable or disable a user account without deleting historical records."""
    target_user = db.session.get(User, user_id)
    if not target_user:
        flash("User not found.", "warning")
        return redirect(url_for("admin.manage_users"))

    if target_user.id == current_user.id:
        flash("You cannot deactivate your own Admin account.", "warning")
        return redirect(url_for("admin.manage_users"))

    target_user.is_active = not target_user.is_active
    db.session.commit()

    state_label = "activated" if target_user.is_active else "deactivated"
    flash(f"Account for {target_user.full_name} has been {state_label}.", "info")
    return redirect(url_for("admin.manage_users"))


@admin_bp.route("/locations", methods=["GET", "POST"])
@role_required("admin")
def manage_locations():
    """Admin-only QR location manager: create locations and generate QR codes."""
    ensure_all_location_qrs()

    form = LocationForm()
    departments = Department.query.order_by(Department.name.asc()).all()
    form.default_department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    if form.validate_on_submit():
        department = db.session.get(Department, form.default_department_id.data)
        if not department:
            flash("Selected department does not exist.", "danger")
            return redirect(url_for("admin.manage_locations"))

        location = Location(
            name=form.name.data.strip(),
            building=form.building.data.strip() if form.building.data else None,
            floor=form.floor.data.strip() if form.floor.data else None,
            default_department_id=department.id,
            qr_token=generate_qr_token(),
            is_active=True,
        )
        db.session.add(location)
        db.session.flush()
        generate_qr_image(location)
        db.session.commit()

        flash(
            f"Location '{location.name}' created with unique QR code for {department.name}.",
            "success",
        )
        return redirect(url_for("admin.manage_locations"))

    locations = Location.query.order_by(Location.created_at.desc()).all()
    qr_urls = {loc.id: get_qr_target_url(loc) for loc in locations}
    return render_template(
        "admin/locations.html",
        form=form,
        locations=locations,
        qr_urls=qr_urls,
        app_base_url=current_app.config["APP_BASE_URL"],
    )


@admin_bp.route("/locations/<int:location_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_location(location_id):
    """Edit an existing campus location without breaking its printed QR token."""
    location = db.session.get(Location, location_id)
    if not location:
        abort(404)

    form = LocationForm(obj=location)
    departments = Department.query.order_by(Department.name.asc()).all()
    form.default_department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    if form.validate_on_submit():
        department = db.session.get(Department, form.default_department_id.data)
        if not department:
            flash("Selected department does not exist.", "danger")
            return redirect(url_for("admin.edit_location", location_id=location.id))

        location.name = form.name.data.strip()
        location.building = form.building.data.strip() if form.building.data else None
        location.floor = form.floor.data.strip() if form.floor.data else None
        location.default_department_id = department.id
        db.session.commit()

        flash(f"Location '{location.name}' updated successfully.", "success")
        return redirect(url_for("admin.manage_locations"))

    return render_template(
        "admin/location_edit.html",
        form=form,
        location=location,
        qr_url=get_qr_target_url(location),
    )


@admin_bp.route("/locations/<int:location_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_location_status(location_id):
    """Activate or deactivate a QR location."""
    location = db.session.get(Location, location_id)
    if not location:
        flash("Location not found.", "warning")
        return redirect(url_for("admin.manage_locations"))

    location.is_active = not location.is_active
    db.session.commit()

    state = "activated" if location.is_active else "deactivated"
    flash(f"QR Location '{location.name}' has been {state}.", "info")
    return redirect(url_for("admin.manage_locations"))


@admin_bp.route("/locations/<int:location_id>/rotate-token", methods=["POST"])
@role_required("admin")
def rotate_location_token(location_id):
    """Issue a new random QR token and regenerate the PNG image."""
    location = db.session.get(Location, location_id)
    if not location:
        abort(404)

    location.qr_token = generate_qr_token()
    generate_qr_image(location)
    db.session.commit()

    flash(
        f"New QR token generated for '{location.name}'. Please reprint its QR card.",
        "warning",
    )
    return redirect(url_for("admin.manage_locations"))


@admin_bp.route("/locations/regenerate-all", methods=["POST"])
@role_required("admin")
def regenerate_all_qrs():
    """Regenerate all location QR PNGs using the active APP_BASE_URL."""
    count = regenerate_all_qr_codes()
    flash(
        f"Regenerated {count} QR code(s) using base URL: {current_app.config['APP_BASE_URL']}",
        "success",
    )
    return redirect(url_for("admin.manage_locations"))


@admin_bp.route("/locations/<int:location_id>/download-qr")
@role_required("admin")
def download_qr(location_id):
    """Download the PNG QR code image for a location."""
    location = db.session.get(Location, location_id)
    if not location:
        abort(404)

    ensure_all_location_qrs()
    if not location.qr_image_path:
        abort(404)

    safe_name = "".join(ch if ch.isalnum() else "_" for ch in location.name).strip("_")
    return send_from_directory(
        current_app.config["QR_FOLDER"],
        location.qr_image_path,
        as_attachment=True,
        download_name=f"QR_{safe_name}.png",
    )


@admin_bp.route("/locations/<int:location_id>/print-card")
@role_required("admin")
def print_qr_card(location_id):
    """Render a clean printable QR poster card for a campus location."""
    location = db.session.get(Location, location_id)
    if not location:
        abort(404)

    ensure_all_location_qrs()
    return render_template(
        "admin/qr_print_card.html",
        location=location,
        qr_url=get_qr_target_url(location),
    )


@admin_bp.route("/sla-config", methods=["GET", "POST"])
@role_required("admin")
def sla_config():
    """Admin-only SLA rule configuration and per-department HOD response window."""
    configs = {c.priority: c for c in SLAConfig.query.all()}
    departments = Department.query.order_by(Department.name.asc()).all()

    sla_form = SLAConfigUpdateForm(prefix="sla")
    dept_form = DepartmentHodWindowForm(prefix="dept")
    dept_form.department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    if request.method == "GET":
        sla_form.high_hours.data = configs["High"].resolution_hours if "High" in configs else 24
        sla_form.medium_hours.data = configs["Medium"].resolution_hours if "Medium" in configs else 72
        sla_form.low_hours.data = configs["Low"].resolution_hours if "Low" in configs else 168
        sla_form.warning_percentage.data = (
            configs["High"].warning_percentage if "High" in configs else 75
        )
        if departments:
            dept_form.department_id.data = departments[0].id
            dept_form.hod_response_hours.data = departments[0].hod_response_hours

    if sla_form.submit.data and sla_form.validate_on_submit():
        updates = {
            "High": sla_form.high_hours.data,
            "Medium": sla_form.medium_hours.data,
            "Low": sla_form.low_hours.data,
        }
        for priority, hours in updates.items():
            row = configs.get(priority)
            if not row:
                row = SLAConfig(priority=priority, resolution_hours=hours)
                db.session.add(row)
            row.resolution_hours = hours
            row.warning_percentage = sla_form.warning_percentage.data
        db.session.commit()
        flash("Global SLA rules updated successfully.", "success")
        return redirect(url_for("admin.sla_config"))

    if dept_form.submit.data and dept_form.validate_on_submit():
        dept = db.session.get(Department, dept_form.department_id.data)
        if not dept:
            flash("Department not found.", "danger")
            return redirect(url_for("admin.sla_config"))
        dept.hod_response_hours = dept_form.hod_response_hours.data
        db.session.commit()
        flash(
            f"HOD response period for {dept.name} set to {dept.hod_response_hours} hours.",
            "success",
        )
        return redirect(url_for("admin.sla_config"))

    return render_template(
        "admin/sla_config.html",
        sla_form=sla_form,
        dept_form=dept_form,
        departments=departments,
        configs=configs,
    )


@admin_bp.route("/sla-check-now", methods=["POST"])
@role_required("admin")
def manual_sla_check():
    """Run an immediate idempotent SLA evaluation across unresolved real complaints."""
    summary = run_sla_check()
    if summary.get("skipped"):
        flash("SLA monitor is already running; skipped overlapping check.", "info")
    else:
        flash(
            f"SLA check completed: {summary['checked']} checked, "
            f"{summary['warnings']} warning(s), {summary['hod']} HOD escalation(s), "
            f"{summary['admin']} Admin escalation(s).",
            "success",
        )
    return redirect(url_for("admin.dashboard"))


def _require_demo_mode():
    """Strictly block SLA Demo Mode routes when disabled in server config."""
    if not current_app.config.get("ENABLE_SLA_DEMO_MODE", False):
        abort(403)


def _generate_demo_ticket_number():
    year = utc_now().year
    prefix = f"DEMO-{year}-"
    seq = Complaint.query.filter(Complaint.ticket_number.like(f"{prefix}%")).count() + 1
    while True:
        candidate = f"{prefix}{seq:04d}"
        if not Complaint.query.filter_by(ticket_number=candidate).first():
            return candidate
        seq += 1


@admin_bp.route("/sla-demo", methods=["GET"])
@role_required("admin")
def sla_demo_panel():
    """Admin-only SLA Demo Mode panel using isolated demo tickets and a virtual clock."""
    _require_demo_mode()

    departments = Department.query.order_by(Department.name.asc()).all()
    form = DemoTicketCreateForm()
    form.department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    demo_complaints = (
        Complaint.query.filter_by(is_demo=True)
        .order_by(Complaint.created_at.desc(), Complaint.id.desc())
        .all()
    )
    return render_template(
        "admin/sla_demo.html",
        form=form,
        demo_complaints=demo_complaints,
    )


@admin_bp.route("/sla-demo/create", methods=["POST"])
@role_required("admin")
def sla_demo_create():
    """Create an isolated [DEMO] ticket for virtual-clock SLA simulation."""
    _require_demo_mode()

    departments = Department.query.order_by(Department.name.asc()).all()
    form = DemoTicketCreateForm()
    form.department_id.choices = [(d.id, f"{d.name} ({d.code})") for d in departments]

    if form.validate_on_submit():
        dept = db.session.get(Department, form.department_id.data)
        if not dept:
            flash("Invalid department.", "danger")
            return redirect(url_for("admin.sla_demo_panel"))

        category = Category.query.filter_by(department_id=dept.id).first()
        if not category:
            category = Category.query.first()
        if not category:
            flash("No category exists to attach to the demo ticket.", "danger")
            return redirect(url_for("admin.sla_demo_panel"))

        now_utc = utc_now()
        priority = form.priority.data
        warning_due_at, sla_due_at = calculate_sla_windows(priority, now_utc)
        officer = find_best_officer(dept.id)

        demo_complaint = Complaint(
            ticket_number=_generate_demo_ticket_number(),
            student_id=current_user.id,
            department_id=dept.id,
            category_id=category.id,
            assigned_officer_id=officer.id if officer else None,
            title=f"[DEMO] {priority} SLA Test Ticket ({dept.code})",
            description="Isolated demo complaint created by Admin for SLA escalation viva testing.",
            priority=priority,
            status="Assigned" if officer else "Submitted",
            submission_source="demo",
            is_demo=True,
            sla_cycle=1,
            reopen_count=0,
            created_at=now_utc,
            updated_at=now_utc,
            cycle_started_at=now_utc,
            warning_due_at=warning_due_at,
            sla_due_at=sla_due_at,
        )
        db.session.add(demo_complaint)
        db.session.flush()
        db.session.add(
            ComplaintLog(
                complaint_id=demo_complaint.id,
                actor_id=current_user.id,
                sla_cycle=1,
                action_type="created",
                remarks=f"Isolated DEMO ticket created by Admin ({priority} SLA).",
                created_at=now_utc,
            )
        )
        db.session.commit()
        flash(f"Created isolated demo ticket {demo_complaint.ticket_number}.", "success")

    return redirect(url_for("admin.sla_demo_panel"))


@admin_bp.route("/sla-demo/<int:complaint_id>/simulate", methods=["POST"])
@role_required("admin")
def sla_demo_simulate(complaint_id):
    """Simulate a virtual future timestamp on an isolated demo complaint ONLY."""
    _require_demo_mode()

    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if not complaint.is_demo:
        abort(403)

    step = request.form.get("step", "")
    hod_hours = (
        complaint.department.hod_response_hours
        if complaint.department and complaint.department.hod_response_hours
        else current_app.config.get("DEFAULT_HOD_RESPONSE_HOURS", 24)
    )

    if step == "step_75":
        simulated_now = complaint.warning_due_at + timedelta(minutes=5)
    elif step == "step_hod":
        simulated_now = complaint.sla_due_at + timedelta(minutes=5)
    elif step == "step_admin":
        hod_due = complaint.hod_due_at or (complaint.sla_due_at + timedelta(hours=hod_hours))
        simulated_now = hod_due + timedelta(minutes=5)
    elif step == "step_catchup":
        simulated_now = complaint.sla_due_at + timedelta(hours=hod_hours, minutes=5)
    else:
        flash("Invalid simulation action.", "danger")
        return redirect(url_for("admin.sla_demo_panel"))

    res = evaluate_complaint_sla(complaint, current_time=simulated_now)
    flash(
        f"Simulated virtual clock {format_ist(simulated_now)} on {complaint.ticket_number}: "
        f"Warning={res['warning']}, HOD={res['hod']}, Admin={res['admin']}.",
        "info",
    )
    return redirect(url_for("admin.sla_demo_panel"))


@admin_bp.route("/sla-demo/clear", methods=["POST"])
@role_required("admin")
def sla_demo_clear():
    """Remove all isolated demo tickets, logs, and notifications without touching real data."""
    _require_demo_mode()

    demo_ids = [c.id for c in Complaint.query.filter_by(is_demo=True).all()]
    if demo_ids:
        Notification.query.filter(Notification.complaint_id.in_(demo_ids)).delete(
            synchronize_session=False
        )
        ComplaintLog.query.filter(ComplaintLog.complaint_id.in_(demo_ids)).delete(
            synchronize_session=False
        )
        Complaint.query.filter(Complaint.id.in_(demo_ids)).delete(
            synchronize_session=False
        )
        db.session.commit()

    flash(f"Cleared {len(demo_ids)} isolated demo ticket(s).", "info")
    return redirect(url_for("admin.sla_demo_panel"))


@admin_bp.route("/analytics")
@role_required("admin")
def analytics():
    """System-wide Chart.js analytics dashboard with date-range and department filters."""
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()
    dept_id = request.args.get("department_id", type=int)

    try:
        complaints = get_filtered_complaints(
            department_id=dept_id,
            start_date_str=start_date or None,
            end_date_str=end_date or None,
        )
    except ValueError as err:
        flash(str(err), "danger")
        complaints = get_filtered_complaints(department_id=dept_id)
        start_date = ""
        end_date = ""

    payload = build_analytics_payload(complaints)
    departments = Department.query.order_by(Department.name.asc()).all()

    return render_template(
        "analytics/report.html",
        scope_title="System-Wide Analytics & Reports",
        scope_subtitle="All Campus Departments (Demo tickets excluded)",
        analytics=payload,
        complaints=complaints,
        departments=departments,
        selected_department_id=dept_id,
        start_date=start_date,
        end_date=end_date,
        export_url=url_for(
            "admin.export_analytics_csv",
            start_date=start_date,
            end_date=end_date,
            department_id=dept_id or "",
        ),
        reset_url=url_for("admin.analytics"),
    )


@admin_bp.route("/analytics/export-csv")
@role_required("admin")
def export_analytics_csv():
    """Export filtered system-wide complaints as a downloadable CSV report."""
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()
    dept_id = request.args.get("department_id", type=int)

    try:
        complaints = get_filtered_complaints(
            department_id=dept_id,
            start_date_str=start_date or None,
            end_date_str=end_date or None,
        )
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(url_for("admin.analytics"))

    csv_data = generate_complaints_csv(complaints)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=grievance_report_admin.csv"
        },
    )
