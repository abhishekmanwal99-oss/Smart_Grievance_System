from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required
from extensions import db
from forms.complaint_forms import (
    CloseComplaintForm,
    CommentForm,
    ComplaintCreateForm,
    HodAssignForm,
    OfficerStatusUpdateForm,
    QRComplaintCreateForm,
    ReopenComplaintForm,
)
from models import Category, Complaint, Location, User
from services.complaint_service import (
    add_comment_to_complaint,
    assign_complaint_by_hod,
    can_user_view_complaint,
    close_complaint_by_student,
    create_complaint,
    get_allowed_staff_transitions,
    reopen_complaint_by_student,
    save_attachment,
    update_complaint_status,
)
from utils.auth_decorators import role_required

complaint_bp = Blueprint("complaints", __name__, url_prefix="/complaints")


def _populate_complaint_form_choices(form):
    """Load active categories and campus locations into ComplaintCreateForm."""
    categories = (
        Category.query.join(Category.department)
        .order_by(Category.name.asc())
        .all()
    )
    locations = Location.query.filter_by(is_active=True).order_by(Location.name.asc()).all()

    form.category_id.choices = [
        (c.id, f"{c.name} ({c.department.name})") for c in categories
    ]
    form.location_id.choices = [
        (loc.id, f"{loc.name} - {loc.building or ''} {loc.floor or ''}".strip(" -"))
        for loc in locations
    ] + [(0, "Other / General Campus")]

    category_meta = {
        str(c.id): {
            "department": c.department.name,
            "priority": c.default_priority,
        }
        for c in categories
    }
    return categories, category_meta


@complaint_bp.route("/new", methods=["GET", "POST"])
@role_required("student")
def submit_complaint():
    """Allow Students to submit a new complaint with auto-department routing."""
    form = ComplaintCreateForm()
    categories, category_meta = _populate_complaint_form_choices(form)

    if request.method == "GET" and categories and not form.category_id.data:
        form.category_id.data = categories[0].id
        form.priority.data = categories[0].default_priority

    if form.validate_on_submit():
        category = db.session.get(Category, form.category_id.data)
        if not category:
            flash("Selected complaint category is invalid.", "danger")
            return render_template(
                "complaints/new.html", form=form, category_meta=category_meta
            ), 400

        location = None
        if form.location_id.data and form.location_id.data > 0:
            location = Location.query.filter_by(
                id=form.location_id.data, is_active=True
            ).first()
            if not location:
                flash("Selected campus location is invalid.", "danger")
                return render_template(
                    "complaints/new.html", form=form, category_meta=category_meta
                ), 400

        try:
            attachment_filename = save_attachment(form.attachment.data)
        except ValueError as err:
            flash(str(err), "danger")
            return render_template(
                "complaints/new.html", form=form, category_meta=category_meta
            ), 400

        complaint = create_complaint(
            student=current_user,
            category=category,
            title=form.title.data,
            description=form.description.data,
            priority=form.priority.data,
            location=location,
            attachment_filename=attachment_filename,
            submission_source="web",
        )

        flash(
            f"Complaint {complaint.ticket_number} submitted and routed to {complaint.department.name}!",
            "success",
        )
        return redirect(url_for("complaints.detail", complaint_id=complaint.id))

    return render_template("complaints/new.html", form=form, category_meta=category_meta)


@complaint_bp.route("/qr/<string:qr_token>", methods=["GET", "POST"])
@role_required("student")
def qr_submit_complaint(qr_token):
    """
    QR-based complaint submission for Students.
    Unauthenticated users are redirected to Login with ?next=/complaints/qr/<token>.
    Location and mapped department are pre-filled and locked on the server.
    """
    location = Location.query.filter_by(qr_token=qr_token).first()
    if not location:
        return (
            render_template(
                "complaints/qr_invalid.html",
                reason="Invalid QR Code",
                message="This QR code does not match any registered campus location.",
            ),
            404,
        )

    if not location.is_active:
        return (
            render_template(
                "complaints/qr_invalid.html",
                reason="Inactive QR Location",
                message=f"The QR reporting point for '{location.name}' is currently inactive.",
            ),
            403,
        )

    categories = (
        Category.query.filter_by(department_id=location.default_department_id)
        .order_by(Category.name.asc())
        .all()
    )
    if not categories:
        return (
            render_template(
                "complaints/qr_invalid.html",
                reason="No Categories Configured",
                message=f"No complaint categories are configured for {location.default_department.name}.",
            ),
            400,
        )

    form = QRComplaintCreateForm()
    form.category_id.choices = [(c.id, c.name) for c in categories]
    category_priorities = {str(c.id): c.default_priority for c in categories}

    if request.method == "GET" and not form.category_id.data:
        form.category_id.data = categories[0].id
        form.priority.data = categories[0].default_priority

    if form.validate_on_submit():
        # Strictly verify category belongs to the QR location's mapped department
        category = Category.query.filter_by(
            id=form.category_id.data,
            department_id=location.default_department_id,
        ).first()
        if not category:
            flash("Invalid category for this QR location's department.", "danger")
            return (
                render_template(
                    "complaints/qr_new.html",
                    form=form,
                    location=location,
                    category_priorities=category_priorities,
                ),
                400,
            )

        try:
            attachment_filename = save_attachment(form.attachment.data)
        except ValueError as err:
            flash(str(err), "danger")
            return (
                render_template(
                    "complaints/qr_new.html",
                    form=form,
                    location=location,
                    category_priorities=category_priorities,
                ),
                400,
            )

        complaint = create_complaint(
            student=current_user,
            category=category,
            title=form.title.data,
            description=form.description.data,
            priority=form.priority.data,
            location=location,
            attachment_filename=attachment_filename,
            submission_source="qr",
        )

        flash(
            f"QR Complaint {complaint.ticket_number} submitted for {location.name} ({location.default_department.name})!",
            "success",
        )
        return redirect(url_for("complaints.detail", complaint_id=complaint.id))

    return render_template(
        "complaints/qr_new.html",
        form=form,
        location=location,
        category_priorities=category_priorities,
    )


@complaint_bp.route("/my")
@role_required("student")
def my_complaints():
    """List only the logged-in student's own complaints."""
    status_filter = request.args.get("status", "").strip()
    query = Complaint.query.filter_by(student_id=current_user.id, is_demo=False)
    if status_filter:
        query = query.filter_by(status=status_filter)

    complaints = query.order_by(Complaint.created_at.desc()).all()
    return render_template(
        "complaints/my_list.html",
        complaints=complaints,
        status_filter=status_filter,
    )


@complaint_bp.route("/<int:complaint_id>")
@login_required
def detail(complaint_id):
    """View a complaint's full details, action controls, and append-only timeline."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)

    if not can_user_view_complaint(current_user, complaint):
        abort(403)

    status_form = None
    transitions = get_allowed_staff_transitions(complaint.status, current_user.role)
    if current_user.role in ("officer", "hod") and transitions:
        status_form = OfficerStatusUpdateForm()
        status_form.new_status.choices = transitions

    assign_form = None
    if current_user.role == "hod" and complaint.status not in ("Resolved", "Closed"):
        dept_officers = (
            User.query.filter_by(
                role="officer",
                department_id=current_user.department_id,
                is_active=True,
            )
            .order_by(User.full_name.asc())
            .all()
        )
        if dept_officers:
            assign_form = HodAssignForm()
            assign_form.officer_id.choices = [
                (o.id, f"{o.full_name} ({o.identifier or o.email})") for o in dept_officers
            ]
            if complaint.assigned_officer_id:
                assign_form.officer_id.data = complaint.assigned_officer_id

    reopen_form = None
    close_form = None
    if current_user.role == "student" and complaint.status == "Resolved":
        reopen_form = ReopenComplaintForm()
        close_form = CloseComplaintForm()

    comment_form = CommentForm() if complaint.status != "Closed" else None

    return render_template(
        "complaints/detail.html",
        complaint=complaint,
        status_form=status_form,
        assign_form=assign_form,
        reopen_form=reopen_form,
        close_form=close_form,
        comment_form=comment_form,
    )


@complaint_bp.route("/<int:complaint_id>/attachment")
@login_required
def download_attachment(complaint_id):
    """Serve complaint attachment only to authorized viewers of that complaint."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint or not complaint.attachment_path:
        abort(404)
    if not can_user_view_complaint(current_user, complaint):
        abort(403)

    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        complaint.attachment_path,
        as_attachment=False,
    )


@complaint_bp.route("/<int:complaint_id>/update-status", methods=["POST"])
@role_required("officer", "hod")
def update_status(complaint_id):
    """Allow assigned Officer or department HOD to advance complaint status."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if not can_user_view_complaint(current_user, complaint):
        abort(403)

    transitions = get_allowed_staff_transitions(complaint.status, current_user.role)
    form = OfficerStatusUpdateForm()
    form.new_status.choices = transitions

    if not transitions:
        flash("No further status updates are available for this complaint.", "warning")
        return redirect(url_for("complaints.detail", complaint_id=complaint.id))

    if form.validate_on_submit():
        try:
            update_complaint_status(
                complaint=complaint,
                actor=current_user,
                new_status=form.new_status.data,
                remarks=form.remarks.data,
            )
            flash(
                f"Complaint {complaint.ticket_number} updated to '{complaint.status}'.",
                "success",
            )
        except ValueError as err:
            flash(str(err), "danger")
    else:
        for field_errors in form.errors.values():
            for err in field_errors:
                flash(err, "danger")

    return redirect(url_for("complaints.detail", complaint_id=complaint.id))


@complaint_bp.route("/<int:complaint_id>/assign", methods=["POST"])
@role_required("hod")
def assign_officer(complaint_id):
    """Allow HOD to assign or reassign a department complaint to an Officer."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if complaint.department_id != current_user.department_id:
        abort(403)

    dept_officers = (
        User.query.filter_by(
            role="officer",
            department_id=current_user.department_id,
            is_active=True,
        )
        .order_by(User.full_name.asc())
        .all()
    )
    form = HodAssignForm()
    form.officer_id.choices = [
        (o.id, f"{o.full_name} ({o.identifier or o.email})") for o in dept_officers
    ]

    if form.validate_on_submit():
        officer = db.session.get(User, form.officer_id.data)
        if not officer:
            flash("Selected officer does not exist.", "danger")
            return redirect(url_for("complaints.detail", complaint_id=complaint.id))
        try:
            assign_complaint_by_hod(
                complaint=complaint,
                officer=officer,
                hod_user=current_user,
                remarks=form.remarks.data or "",
            )
            flash(
                f"Complaint {complaint.ticket_number} assigned to {officer.full_name}.",
                "success",
            )
        except ValueError as err:
            flash(str(err), "danger")
    else:
        for field_errors in form.errors.values():
            for err in field_errors:
                flash(err, "danger")

    return redirect(url_for("complaints.detail", complaint_id=complaint.id))


@complaint_bp.route("/<int:complaint_id>/reopen", methods=["POST"])
@role_required("student")
def reopen_complaint(complaint_id):
    """Allow the owning Student to reopen a Resolved complaint with a mandatory reason."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if complaint.student_id != current_user.id:
        abort(403)

    form = ReopenComplaintForm()
    if form.validate_on_submit():
        try:
            reopen_complaint_by_student(
                complaint=complaint,
                student=current_user,
                reopen_reason=form.reopen_reason.data,
            )
            flash(
                f"Complaint {complaint.ticket_number} has been reopened (Cycle {complaint.sla_cycle}).",
                "warning",
            )
        except (ValueError, PermissionError) as err:
            flash(str(err), "danger")
    else:
        for field_errors in form.errors.values():
            for err in field_errors:
                flash(err, "danger")

    return redirect(url_for("complaints.detail", complaint_id=complaint.id))


@complaint_bp.route("/<int:complaint_id>/close", methods=["POST"])
@role_required("student")
def close_complaint(complaint_id):
    """Allow the owning Student to accept a Resolved complaint and mark it Closed."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if complaint.student_id != current_user.id:
        abort(403)

    form = CloseComplaintForm()
    if form.validate_on_submit():
        try:
            close_complaint_by_student(
                complaint=complaint,
                student=current_user,
                feedback=form.feedback.data or "",
            )
            flash(f"Complaint {complaint.ticket_number} closed. Thank you!", "success")
        except (ValueError, PermissionError) as err:
            flash(str(err), "danger")
    else:
        flash("Unable to close complaint. Please try again.", "danger")

    return redirect(url_for("complaints.detail", complaint_id=complaint.id))


@complaint_bp.route("/<int:complaint_id>/comment", methods=["POST"])
@login_required
def add_comment(complaint_id):
    """Append a progress comment to an open complaint's timeline."""
    complaint = db.session.get(Complaint, complaint_id)
    if not complaint:
        abort(404)
    if not can_user_view_complaint(current_user, complaint):
        abort(403)

    form = CommentForm()
    if form.validate_on_submit():
        try:
            add_comment_to_complaint(complaint, current_user, form.message.data)
            flash("Comment added to timeline.", "info")
        except ValueError as err:
            flash(str(err), "warning")
    else:
        for field_errors in form.errors.values():
            for err in field_errors:
                flash(err, "danger")

    return redirect(url_for("complaints.detail", complaint_id=complaint.id))
