import csv
import io
import os
import tempfile
from datetime import timedelta
import pytest
from app import create_app
from config import Config
from extensions import db
from models import Category, Complaint, Department, Location, Notification, SLAConfig, User
from services.analytics_service import build_analytics_payload, generate_complaints_csv
from services.sla_service import run_sla_check
from utils.time_utils import to_ist


class Phase6TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    APP_BASE_URL = "http://192.168.1.99:5000"
    ENABLE_SLA_DEMO_MODE = False


@pytest.fixture
def app():
    with tempfile.TemporaryDirectory() as tmp_dir:
        Phase6TestConfig.QR_FOLDER = os.path.join(tmp_dir, "qr")
        Phase6TestConfig.UPLOAD_FOLDER = os.path.join(tmp_dir, "uploads")
        app = create_app(Phase6TestConfig)

        with app.app_context():
            db.create_all()
            db.session.add_all(
                [
                    SLAConfig(priority="High", resolution_hours=24, warning_percentage=75),
                    SLAConfig(priority="Medium", resolution_hours=72, warning_percentage=75),
                    SLAConfig(priority="Low", resolution_hours=168, warning_percentage=75),
                ]
            )

            it_dept = Department(name="IT & Network", code="IT", hod_response_hours=24)
            lib_dept = Department(name="Library Services", code="LIB", hod_response_hours=24)
            db.session.add_all([it_dept, lib_dept])
            db.session.flush()

            cat_wifi = Category(
                name="Wi-Fi Down", department_id=it_dept.id, default_priority="High"
            )
            cat_book = Category(
                name="Book Unavailable", department_id=lib_dept.id, default_priority="Low"
            )
            db.session.add_all([cat_wifi, cat_book])

            admin = User(
                full_name="System Admin",
                email="admin@campus.edu",
                identifier="ADM-1",
                role="admin",
            )
            admin.set_password("Pass@123")

            hod_it = User(
                full_name="IT HOD",
                email="hod.it@campus.edu",
                identifier="HOD-IT",
                role="hod",
                department_id=it_dept.id,
            )
            hod_it.set_password("Pass@123")

            hod_lib = User(
                full_name="Library HOD",
                email="hod.lib@campus.edu",
                identifier="HOD-LIB",
                role="hod",
                department_id=lib_dept.id,
            )
            hod_lib.set_password("Pass@123")

            off_it = User(
                full_name="IT Officer",
                email="off.it@campus.edu",
                identifier="EMP-1",
                role="officer",
                department_id=it_dept.id,
            )
            off_it.set_password("Pass@123")

            db.session.add_all([admin, hod_it, hod_lib, off_it])
            db.session.commit()
            yield app
            db.session.remove()
            db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password="Pass@123"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def logout(client):
    return client.post("/logout", follow_redirects=False)


def test_analytics_rbac_and_hod_department_scoping(client, app):
    # Register a student and submit one IT complaint + one Library complaint
    client.post(
        "/register",
        data={
            "full_name": "Neha Student",
            "email": "neha@campus.edu",
            "phone": "9876543210",
            "identifier": "MCA-101",
            "password": "Pass@123",
            "confirm_password": "Pass@123",
        },
    )

    # Student and Officer must be blocked (403) from analytics & CSV export
    login(client, "neha@campus.edu")
    assert client.get("/admin/analytics").status_code == 403
    assert client.get("/hod/analytics").status_code == 403
    assert client.get("/admin/analytics/export-csv").status_code == 403
    assert client.get("/hod/analytics/export-csv").status_code == 403

    with app.app_context():
        cat_wifi = Category.query.filter_by(name="Wi-Fi Down").first()
        cat_book = Category.query.filter_by(name="Book Unavailable").first()
        wifi_id, book_id = cat_wifi.id, cat_book.id

    client.post(
        "/complaints/new",
        data={
            "title": "IT Router Issue",
            "category_id": str(wifi_id),
            "priority": "High",
            "location_id": "0",
            "description": "Router offline in Lab 1.",
        },
    )
    client.post(
        "/complaints/new",
        data={
            "title": "=SUM(1,1) Library Issue",
            "category_id": str(book_id),
            "priority": "Low",
            "location_id": "0",
            "description": "Missing book from reading room.",
        },
    )

    logout(client)
    login(client, "off.it@campus.edu")
    assert client.get("/admin/analytics").status_code == 403
    assert client.get("/hod/analytics").status_code == 403

    # Library HOD sees ONLY Library complaint in analytics and CSV
    logout(client)
    login(client, "hod.lib@campus.edu")
    hod_page = client.get("/hod/analytics")
    assert hod_page.status_code == 200
    assert b"Library Issue" in hod_page.data
    assert b"IT Router Issue" not in hod_page.data

    hod_csv = client.get("/hod/analytics/export-csv")
    assert hod_csv.status_code == 200
    assert "text/csv" in hod_csv.headers["Content-Type"]
    rows = list(csv.reader(io.StringIO(hod_csv.data.decode("utf-8"))))
    assert len(rows) == 2  # header + 1 Library ticket
    assert rows[1][1].startswith("'=SUM(1,1)")  # CSV formula injection escaped!

    # Admin sees BOTH departments and can filter by IST date range
    logout(client)
    login(client, "admin@campus.edu")
    admin_page = client.get("/admin/analytics")
    assert admin_page.status_code == 200
    assert b"IT Router Issue" in admin_page.data
    assert b"Library Issue" in admin_page.data

    with app.app_context():
        today_ist = to_ist(Complaint.query.first().created_at).strftime("%Y-%m-%d")

    filtered = client.get(f"/admin/analytics?start_date={today_ist}&end_date={today_ist}")
    assert filtered.status_code == 200
    assert b"IT Router Issue" in filtered.data

    past = client.get("/admin/analytics?start_date=2020-01-01&end_date=2020-01-02")
    assert past.status_code == 200
    assert b"No complaints match" in past.data

    admin_csv = client.get("/admin/analytics/export-csv")
    admin_rows = list(csv.reader(io.StringIO(admin_csv.data.decode("utf-8"))))
    assert len(admin_rows) == 3  # header + 2 tickets


def test_complete_end_to_end_system_flow(client, app):
    # 1. Admin creates a QR location
    login(client, "admin@campus.edu")
    with app.app_context():
        lib_dept = Department.query.filter_by(code="LIB").first()
        it_dept = Department.query.filter_by(code="IT").first()
        lib_id, it_id = lib_dept.id, it_dept.id

    client.post(
        "/admin/locations",
        data={
            "name": "Reading Hall 2",
            "building": "Library",
            "floor": "2nd Floor",
            "default_department_id": str(lib_id),
        },
    )
    with app.app_context():
        loc = Location.query.filter_by(name="Reading Hall 2").first()
        qr_token = loc.qr_token

    # 2. Student registers
    logout(client)
    client.post(
        "/register",
        data={
            "full_name": "Arjun Student",
            "email": "arjun@campus.edu",
            "phone": "9123456789",
            "identifier": "MCA-202",
            "password": "Pass@123",
            "confirm_password": "Pass@123",
        },
    )

    # 3. Unauthenticated QR scan -> login -> redirect back to QR form -> submit QR complaint
    scan_redirect = client.get(f"/complaints/qr/{qr_token}", follow_redirects=False)
    assert scan_redirect.status_code == 302
    post_login = client.post(
        scan_redirect.headers["Location"],
        data={"email": "arjun@campus.edu", "password": "Pass@123"},
        follow_redirects=False,
    )
    assert post_login.status_code == 302
    assert qr_token in post_login.headers["Location"]

    with app.app_context():
        cat_book = Category.query.filter_by(department_id=lib_id).first()
        cat_wifi = Category.query.filter_by(department_id=it_id).first()
        book_id, wifi_id = cat_book.id, cat_wifi.id

    client.post(
        f"/complaints/qr/{qr_token}",
        data={
            "title": "Need extra copies of OS book",
            "category_id": str(book_id),
            "priority": "Low",
            "description": "All copies issued out before exam week.",
        },
    )

    # 4. Student also submits a High-priority IT web complaint (auto-assigned to IT Officer)
    client.post(
        "/complaints/new",
        data={
            "title": "Campus Wi-Fi dead in Block A",
            "category_id": str(wifi_id),
            "priority": "High",
            "location_id": "0",
            "description": "Cannot access portal or lab resources.",
        },
    )

    with app.app_context():
        qr_cmp = Complaint.query.filter_by(submission_source="qr").first()
        web_cmp = Complaint.query.filter_by(submission_source="web").first()
        assert qr_cmp is not None
        assert web_cmp is not None
        assert web_cmp.status == "Assigned"
        qr_id, web_id = qr_cmp.id, web_cmp.id

    # 5. IT Officer resolves the High-priority ticket -> Student reopens -> Escalates via SLA checks
    logout(client)
    login(client, "off.it@campus.edu")
    client.post(
        f"/complaints/{web_id}/update-status",
        data={"new_status": "Resolved", "remarks": "Restarted core switch."},
    )

    logout(client)
    login(client, "arjun@campus.edu")
    client.post(
        f"/complaints/{web_id}/reopen",
        data={"reopen_reason": "Wi-Fi stopped working again after 15 minutes."},
    )

    # 6. Trigger SLA warning (18h), HOD escalation (24h), Admin escalation (48h+) on Cycle 2
    with app.app_context():
        web_cmp = db.session.get(Complaint, web_id)
        cycle2_start = web_cmp.cycle_started_at
        run_sla_check(current_time=cycle2_start + timedelta(hours=19))
        db.session.refresh(web_cmp)
        assert web_cmp.warning_sent is True
        assert web_cmp.escalation_level == 0

        run_sla_check(current_time=cycle2_start + timedelta(hours=25))
        db.session.refresh(web_cmp)
        assert web_cmp.escalation_level == 1

        run_sla_check(current_time=cycle2_start + timedelta(hours=49))
        db.session.refresh(web_cmp)
        assert web_cmp.escalation_level == 2

        # Verify Admin received Admin escalation notification & analytics reflects both tickets
        admin = User.query.filter_by(role="admin").first()
        assert Notification.query.filter_by(user_id=admin.id, complaint_id=web_id).count() >= 1

        payload = build_analytics_payload(
            Complaint.query.filter_by(is_demo=False).all(),
            reference_time=cycle2_start + timedelta(hours=49),
        )
        assert payload["kpis"]["total"] == 2
        assert payload["kpis"]["qr_count"] == 1
        assert payload["kpis"]["web_count"] == 1
        assert payload["kpis"]["admin_escalated"] == 1
        assert payload["kpis"]["sla_breached"] == 1

    # 7. Admin views notifications, analytics, and exports CSV
    logout(client)
    login(client, "admin@campus.edu")
    notif_page = client.get("/notifications/")
    assert notif_page.status_code == 200
    assert b"Escalated to Admin" in notif_page.data

    analytics_page = client.get("/admin/analytics")
    assert analytics_page.status_code == 200
    assert b"Chart.js" in analytics_page.data or b"deptChart" in analytics_page.data

    csv_resp = client.get("/admin/analytics/export-csv")
    assert csv_resp.status_code == 200
    assert b"CMP-" in csv_resp.data
    assert b"Level-2 (Admin)" in csv_resp.data
