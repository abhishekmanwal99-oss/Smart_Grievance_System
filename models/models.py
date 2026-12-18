import uuid
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from extensions import db
from utils.time_utils import utc_now


class Department(db.Model):
    """Represents a campus department responsible for handling grievances."""

    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False)
    hod_response_hours = db.Column(db.Integer, nullable=False, default=24)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    users = db.relationship("User", back_populates="department", lazy=True)
    locations = db.relationship("Location", back_populates="default_department", lazy=True)
    categories = db.relationship("Category", back_populates="department", lazy=True)
    complaints = db.relationship("Complaint", back_populates="department", lazy=True)

    def __repr__(self):
        return f"<Department {self.code}: {self.name}>"


class User(UserMixin, db.Model):
    """Represents all system users: student, officer, hod, and admin."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20), nullable=True)
    identifier = db.Column(db.String(50), nullable=True)  # Roll No. or Employee ID
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")  # student, officer, hod, admin
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    department = db.relationship("Department", back_populates="users")
    submitted_complaints = db.relationship(
        "Complaint",
        foreign_keys="Complaint.student_id",
        back_populates="student",
        lazy=True,
    )
    assigned_complaints = db.relationship(
        "Complaint",
        foreign_keys="Complaint.assigned_officer_id",
        back_populates="assigned_officer",
        lazy=True,
    )
    notifications = db.relationship("Notification", back_populates="user", lazy=True)

    def set_password(self, raw_password):
        """Hash and store a user's password securely."""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        """Verify a plain-text password against the stored hash."""
        return check_password_hash(self.password_hash, raw_password)

    def __repr__(self):
        return f"<User {self.email} ({self.role})>"


class Location(db.Model):
    """Physical location linked to a unique non-guessable QR token."""

    __tablename__ = "locations"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    building = db.Column(db.String(100), nullable=True)
    floor = db.Column(db.String(50), nullable=True)
    default_department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    qr_token = db.Column(
        db.String(64),
        unique=True,
        nullable=False,
        default=lambda: uuid.uuid4().hex,
        index=True,
    )
    qr_image_path = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    default_department = db.relationship("Department", back_populates="locations")
    complaints = db.relationship("Complaint", back_populates="location", lazy=True)

    def __repr__(self):
        return f"<Location {self.name}>"


class Category(db.Model):
    """Issue category mapped to a department and default SLA priority."""

    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    default_priority = db.Column(db.String(20), nullable=False, default="Medium")  # High, Medium, Low
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    department = db.relationship("Department", back_populates="categories")
    complaints = db.relationship("Complaint", back_populates="category", lazy=True)

    def __repr__(self):
        return f"<Category {self.name} ({self.default_priority})>"


class SLAConfig(db.Model):
    """Configurable SLA resolution durations and warning threshold per priority."""

    __tablename__ = "sla_configs"

    id = db.Column(db.Integer, primary_key=True)
    priority = db.Column(db.String(20), unique=True, nullable=False)  # High, Medium, Low
    resolution_hours = db.Column(db.Integer, nullable=False)
    warning_percentage = db.Column(db.Integer, nullable=False, default=75)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    def __repr__(self):
        return f"<SLAConfig {self.priority}: {self.resolution_hours}h>"


class Complaint(db.Model):
    """Core grievance record with UTC timestamps, SLA cycle tracking, and escalation state."""

    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    ticket_number = db.Column(db.String(30), unique=True, nullable=False, index=True)

    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("locations.id"), nullable=True)
    assigned_officer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=False)  # High, Medium, Low
    status = db.Column(
        db.String(30),
        nullable=False,
        default="Submitted",
    )  # Submitted, Assigned, In Progress, Resolved, Closed, Reopened
    submission_source = db.Column(db.String(20), nullable=False, default="web")  # web, qr
    attachment_path = db.Column(db.String(255), nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)

    # Marks isolated Admin Demo Mode complaints so real data is never mixed or mutated
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)

    # Reopening & cycle tracking (preserves original history across reopens)
    sla_cycle = db.Column(db.Integer, nullable=False, default=1)
    reopen_count = db.Column(db.Integer, nullable=False, default=0)

    # All timestamps stored consistently in UTC
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)
    cycle_started_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    first_resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    # SLA deadlines & escalation tracking
    warning_due_at = db.Column(db.DateTime, nullable=False)
    sla_due_at = db.Column(db.DateTime, nullable=False)
    warning_sent = db.Column(db.Boolean, nullable=False, default=False)
    escalation_level = db.Column(db.Integer, nullable=False, default=0)  # 0=Normal, 1=HOD, 2=Admin
    hod_escalated_at = db.Column(db.DateTime, nullable=True)
    hod_due_at = db.Column(db.DateTime, nullable=True)
    admin_escalated_at = db.Column(db.DateTime, nullable=True)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="submitted_complaints")
    assigned_officer = db.relationship(
        "User", foreign_keys=[assigned_officer_id], back_populates="assigned_complaints"
    )
    department = db.relationship("Department", back_populates="complaints")
    category = db.relationship("Category", back_populates="complaints")
    location = db.relationship("Location", back_populates="complaints")
    logs = db.relationship(
        "ComplaintLog",
        back_populates="complaint",
        order_by="(ComplaintLog.created_at.asc(), ComplaintLog.id.asc())",
        lazy=True,
    )
    notifications = db.relationship("Notification", back_populates="complaint", lazy=True)

    def __repr__(self):
        return f"<Complaint {self.ticket_number} [{self.status}]>"


class ComplaintLog(db.Model):
    """Append-only audit trail for complaint actions and SLA events."""

    __tablename__ = "complaint_logs"

    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)  # None = System SLA Monitor
    sla_cycle = db.Column(db.Integer, nullable=False, default=1)
    action_type = db.Column(db.String(40), nullable=False)
    remarks = db.Column(db.Text, nullable=True)

    # Unique key (e.g. "cmp_5:cycle_1:sla_warning") prevents duplicate automated logs
    event_key = db.Column(db.String(120), unique=True, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    complaint = db.relationship("Complaint", back_populates="logs")
    actor = db.relationship("User")

    def __repr__(self):
        return f"<ComplaintLog {self.complaint_id} {self.action_type}>"


class Notification(db.Model):
    """In-app notifications with deduplication via (user_id, event_key)."""

    __tablename__ = "notifications"
    __table_args__ = (
        db.UniqueConstraint("user_id", "event_key", name="uq_notification_user_event"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.id"), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    level = db.Column(db.String(20), nullable=False, default="info")  # info, warning, danger
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    event_key = db.Column(db.String(120), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="notifications")
    complaint = db.relationship("Complaint", back_populates="notifications")

    def __repr__(self):
        return f"<Notification to User {self.user_id}: {self.title}>"
