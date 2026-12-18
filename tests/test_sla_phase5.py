from datetime import timedelta
import pytest
from app import create_app
from config import Config
from extensions import db
from models import Category, Complaint, ComplaintLog, Department, Notification, SLAConfig, User
from services.complaint_service import create_complaint
from services.sla_service import evaluate_complaint_sla, run_sla_check
from utils.time_utils import utc_now


class Phase5TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    ENABLE_SLA_DEMO_MODE = False


class Phase5DemoEnabledConfig(Phase5TestConfig):
    ENABLE_SLA_DEMO_MODE = True


def _seed_test_data():
    db.session.add_all(
        [
            SLAConfig(priority="High", resolution_hours=24, warning_percentage=75),
            SLAConfig(priority="Medium", resolution_hours=72, warning_percentage=75),
            SLAConfig(priority="Low", resolution_hours=168, warning_percentage=75),
        ]
    )
    dept = Department(name="IT & Network", code="IT", hod_response_hours=24)
    db.session.add(dept)
    db.session.flush()

    cat_high = Category(name="Wi-Fi Down", department_id=dept.id, default_priority="High")
    cat_med = Category(name="PC Issue", department_id=dept.id, default_priority="Medium")
    cat_low = Category(name="Printer Ink", department_id=dept.id, default_priority="Low")
    db.session.add_all([cat_high, cat_med, cat_low])

    admin = User(full_name="Admin", email="admin@campus.edu", identifier="ADM-1", role="admin")
    admin.set_password("Pass@123")

    hod = User(
        full_name="IT HOD",
        email="hod@campus.edu",
        identifier="HOD-1",
        role="hod",
        department_id=dept.id,
    )
    hod.set_password("Pass@123")

    officer = User(
        full_name="IT Officer",
        email="officer@campus.edu",
        identifier="OFF-1",
        role="officer",
        department_id=dept.id,
    )
    officer.set_password("Pass@123")

    student = User(
        full_name="Student",
        email="student@campus.edu",
        identifier="STU-1",
        role="student",
    )
    student.set_password("Pass@123")

    db.session.add_all([admin, hod, officer, student])
    db.session.commit()


@pytest.fixture
def app():
    app = create_app(Phase5TestConfig)
    with app.app_context():
        db.create_all()
        _seed_test_data()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def demo_app():
    app = create_app(Phase5DemoEnabledConfig)
    with app.app_context():
        db.create_all()
        _seed_test_data()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def demo_client(demo_app):
    return demo_app.test_client()


def login(client, email, password="Pass@123"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


@pytest.mark.parametrize(
    "priority,total_hours,warn_hours",
    [
        ("High", 24, 18),
        ("Medium", 72, 54),
        ("Low", 168, 126),
    ],
)
def test_75_percent_warning_for_all_priorities(app, priority, total_hours, warn_hours):
    with app.app_context():
        student = User.query.filter_by(role="student").first()
        cat = Category.query.filter_by(default_priority=priority).first()
        c = create_complaint(
            student=student,
            category=cat,
            title=f"{priority} issue",
            description="Testing 75% SLA warning threshold.",
            priority=priority,
        )

        # Before 75% -> no warning
        before = c.cycle_started_at + timedelta(hours=warn_hours - 1)
        res_before = evaluate_complaint_sla(c, current_time=before)
        assert res_before == {"warning": False, "hod": False, "admin": False}
        assert c.warning_sent is False

        # At 75% -> warning fires, not escalated
        at_warn = c.cycle_started_at + timedelta(hours=warn_hours, minutes=1)
        res_warn = evaluate_complaint_sla(c, current_time=at_warn)
        assert res_warn == {"warning": True, "hod": False, "admin": False}
        assert c.warning_sent is True
        assert c.escalation_level == 0
        assert ComplaintLog.query.filter_by(complaint_id=c.id, action_type="sla_warning").count() == 1

        # Notifications sent to Officer and HOD
        hod = User.query.filter_by(role="hod").first()
        officer = User.query.filter_by(role="officer").first()
        assert Notification.query.filter_by(user_id=hod.id, complaint_id=c.id, level="warning").count() == 1
        assert Notification.query.filter_by(user_id=officer.id, complaint_id=c.id, level="warning").count() == 1


def test_hod_and_admin_escalation_and_idempotency(app):
    with app.app_context():
        student = User.query.filter_by(role="student").first()
        cat = Category.query.filter_by(default_priority="High").first()
        c = create_complaint(
            student=student,
            category=cat,
            title="Critical server outage",
            description="Server down in Lab 1.",
            priority="High",
        )
        start = c.cycle_started_at

        # Step 1: 75% warning (18h)
        run_sla_check(current_time=start + timedelta(hours=18, minutes=5))
        db.session.refresh(c)
        assert c.warning_sent is True
        assert c.escalation_level == 0

        # Step 2: SLA breach -> Level-1 HOD (24h)
        run_sla_check(current_time=start + timedelta(hours=25))
        db.session.refresh(c)
        assert c.escalation_level == 1
        assert c.hod_escalated_at == c.sla_due_at
        assert c.hod_due_at == c.sla_due_at + timedelta(hours=24)

        # Step 3: HOD response window expired -> Level-2 Admin (48h+)
        run_sla_check(current_time=start + timedelta(hours=49))
        db.session.refresh(c)
        assert c.escalation_level == 2
        assert c.admin_escalated_at == c.hod_due_at

        # Step 4: Repeated SLA checks must produce ZERO duplicate logs or notifications
        for _ in range(3):
            res = run_sla_check(current_time=start + timedelta(hours=60))
            assert res["warnings"] == 0
            assert res["hod"] == 0
            assert res["admin"] == 0

        assert ComplaintLog.query.filter_by(complaint_id=c.id, action_type="sla_warning").count() == 1
        assert ComplaintLog.query.filter_by(complaint_id=c.id, action_type="escalated_hod").count() == 1
        assert ComplaintLog.query.filter_by(complaint_id=c.id, action_type="escalated_admin").count() == 1

        admin = User.query.filter_by(role="admin").first()
        assert (
            Notification.query.filter_by(
                user_id=admin.id,
                complaint_id=c.id,
                event_key=f"cmp_{c.id}:cycle_1:escalated_admin",
            ).count()
            == 1
        )


def test_missed_sla_checks_recorded_chronologically(app):
    with app.app_context():
        student = User.query.filter_by(role="student").first()
        cat = Category.query.filter_by(default_priority="High").first()
        c = create_complaint(
            student=student,
            category=cat,
            title="Missed check catch-up",
            description="Testing chronological catch-up after downtime.",
            priority="High",
        )
        start = c.cycle_started_at

        # Jump straight past warning (18h), HOD breach (24h), and Admin breach (48h)
        res = run_sla_check(current_time=start + timedelta(hours=55))
        assert res["warnings"] == 1
        assert res["hod"] == 1
        assert res["admin"] == 1

        db.session.refresh(c)
        sla_logs = (
            ComplaintLog.query.filter(
                ComplaintLog.complaint_id == c.id,
                ComplaintLog.action_type.in_(["sla_warning", "escalated_hod", "escalated_admin"]),
            )
            .order_by(ComplaintLog.created_at.asc(), ComplaintLog.id.asc())
            .all()
        )
        assert [l.action_type for l in sla_logs] == [
            "sla_warning",
            "escalated_hod",
            "escalated_admin",
        ]
        assert sla_logs[0].created_at < sla_logs[1].created_at < sla_logs[2].created_at


def test_resolved_and_closed_complaints_never_escalated(app):
    with app.app_context():
        student = User.query.filter_by(role="student").first()
        cat = Category.query.filter_by(default_priority="High").first()

        c_res = create_complaint(
            student=student, category=cat, title="Resolved ticket", description="Already fixed.", priority="High"
        )
        c_res.status = "Resolved"
        c_res.resolved_at = utc_now()

        c_cls = create_complaint(
            student=student, category=cat, title="Closed ticket", description="Already closed.", priority="High"
        )
        c_cls.status = "Closed"
        c_cls.resolved_at = utc_now()
        db.session.commit()

        future = utc_now() + timedelta(hours=100)
        res = run_sla_check(current_time=future)
        assert res["checked"] == 0
        assert res["warnings"] == 0
        assert res["hod"] == 0
        assert res["admin"] == 0

        db.session.refresh(c_res)
        db.session.refresh(c_cls)
        assert c_res.warning_sent is False
        assert c_res.escalation_level == 0
        assert c_cls.warning_sent is False
        assert c_cls.escalation_level == 0


def test_demo_mode_disabled_by_default_and_rbac_enforced(client):
    # Student blocked from SLA config and Demo Mode
    login(client, "student@campus.edu")
    assert client.get("/admin/sla-config").status_code == 403
    assert client.get("/admin/sla-demo").status_code == 403

    # Even Admin gets 403 on Demo Mode when ENABLE_SLA_DEMO_MODE is False
    client.post("/logout")
    login(client, "admin@campus.edu")
    assert client.get("/admin/sla-config").status_code == 200
    assert client.get("/admin/sla-demo").status_code == 403


def test_demo_mode_isolation_from_real_complaints(demo_client, demo_app):
    # Create a real complaint first
    with demo_app.app_context():
        student = User.query.filter_by(role="student").first()
        cat = Category.query.filter_by(default_priority="High").first()
        real_c = create_complaint(
            student=student,
            category=cat,
            title="Real production ticket",
            description="Must never be touched by Demo Mode.",
            priority="High",
        )
        real_id = real_c.id
        real_created = real_c.created_at
        dept_id = cat.department_id

    # Admin creates and simulates an isolated demo ticket
    login(demo_client, "admin@campus.edu")
    create_resp = demo_client.post(
        "/admin/sla-demo/create",
        data={"department_id": str(dept_id), "priority": "High"},
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"DEMO-" in create_resp.data

    with demo_app.app_context():
        demo_c = Complaint.query.filter_by(is_demo=True).first()
        assert demo_c is not None
        demo_id = demo_c.id

    # Simulate catch-up on demo ticket
    sim_resp = demo_client.post(
        f"/admin/sla-demo/{demo_id}/simulate",
        data={"step": "step_catchup"},
        follow_redirects=True,
    )
    assert sim_resp.status_code == 200

    with demo_app.app_context():
        demo_c = db.session.get(Complaint, demo_id)
        real_c = db.session.get(Complaint, real_id)
        assert demo_c.warning_sent is True
        assert demo_c.escalation_level == 2
        # Real ticket is completely untouched
        assert real_c.warning_sent is False
        assert real_c.escalation_level == 0
        assert real_c.created_at == real_created

    # Non-admin student cannot view the isolated demo complaint
    demo_client.post("/logout")
    login(demo_client, "student@campus.edu")
    assert demo_client.get(f"/complaints/{demo_id}").status_code == 403

    # Admin clears demo data -> real complaint stays intact
    demo_client.post("/logout")
    login(demo_client, "admin@campus.edu")
    demo_client.post("/admin/sla-demo/clear", follow_redirects=True)
    with demo_app.app_context():
        assert Complaint.query.filter_by(is_demo=True).count() == 0
        assert db.session.get(Complaint, real_id) is not None


def test_apscheduler_configured_when_not_testing():
    class NonTestConfig(Phase5TestConfig):
        TESTING = False
        DEBUG = False

    non_test_app = create_app(NonTestConfig)
    scheduler = non_test_app.extensions.get("sla_scheduler")
    try:
        assert scheduler is not None
        assert scheduler.running is True
        job = scheduler.get_job("sla_monitor_job")
        assert job is not None
        assert job.max_instances == 1
        assert job.coalesce is True
    finally:
        if scheduler and scheduler.running:
            scheduler.shutdown(wait=False)
