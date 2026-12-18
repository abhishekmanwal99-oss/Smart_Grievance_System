import os
import tempfile
from urllib.parse import unquote
import pytest
from app import create_app
from config import Config
from extensions import db
from models import Category, Complaint, Department, Location, SLAConfig, User
from services.qr_service import get_qr_target_url


class Phase4TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    APP_BASE_URL = "http://192.168.1.50:5000"


@pytest.fixture
def app():
    with tempfile.TemporaryDirectory() as tmp_dir:
        Phase4TestConfig.QR_FOLDER = os.path.join(tmp_dir, "qr")
        Phase4TestConfig.UPLOAD_FOLDER = os.path.join(tmp_dir, "uploads")
        app = create_app(Phase4TestConfig)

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
            mnt_dept = Department(name="Maintenance", code="MNT", hod_response_hours=24)
            db.session.add_all([it_dept, mnt_dept])
            db.session.flush()

            cat_wifi = Category(
                name="Wi-Fi Down", department_id=it_dept.id, default_priority="High"
            )
            cat_water = Category(
                name="Water Leakage", department_id=mnt_dept.id, default_priority="High"
            )
            db.session.add_all([cat_wifi, cat_water])

            admin = User(
                full_name="Admin User", email="admin@campus.edu", identifier="ADM-1", role="admin"
            )
            admin.set_password("Pass@123")

            student = User(
                full_name="Student User", email="stu@campus.edu", identifier="STU-1", role="student"
            )
            student.set_password("Pass@123")

            officer = User(
                full_name="IT Officer",
                email="off@campus.edu",
                identifier="OFF-1",
                role="officer",
                department_id=it_dept.id,
            )
            officer.set_password("Pass@123")

            db.session.add_all([admin, student, officer])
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


def test_admin_location_crud_qr_generation_and_no_localhost(client, app):
    # Non-admin must be blocked from location management
    login(client, "stu@campus.edu")
    assert client.get("/admin/locations").status_code == 403
    logout(client)

    login(client, "admin@campus.edu")
    with app.app_context():
        it_dept = Department.query.filter_by(code="IT").first()
        mnt_dept = Department.query.filter_by(code="MNT").first()
        it_id, mnt_id = it_dept.id, mnt_dept.id

    # Create two locations and verify unique tokens & PNGs
    client.post(
        "/admin/locations",
        data={
            "name": "Computer Lab 2",
            "building": "Academic Block A",
            "floor": "3rd Floor",
            "default_department_id": str(it_id),
        },
        follow_redirects=True,
    )
    client.post(
        "/admin/locations",
        data={
            "name": "Hostel Washroom",
            "building": "Hostel B",
            "floor": "1st Floor",
            "default_department_id": str(mnt_id),
        },
        follow_redirects=True,
    )

    with app.app_context():
        locs = Location.query.order_by(Location.id.asc()).all()
        assert len(locs) == 2
        assert locs[0].qr_token != locs[1].qr_token
        for loc in locs:
            png_path = os.path.join(app.config["QR_FOLDER"], loc.qr_image_path)
            assert os.path.exists(png_path)
            target_url = get_qr_target_url(loc)
            assert target_url.startswith("http://192.168.1.50:5000/complaints/qr/")
            assert "localhost" not in target_url
        lab_id = locs[0].id

    # Test PNG download and printable QR card
    dl = client.get(f"/admin/locations/{lab_id}/download-qr")
    assert dl.status_code == 200
    assert dl.data.startswith(b"\x89PNG")

    card = client.get(f"/admin/locations/{lab_id}/print-card")
    assert card.status_code == 200
    assert b"Computer Lab 2" in card.data
    assert b"http://192.168.1.50:5000/complaints/qr/" in card.data

    # Test editing preserves token
    with app.app_context():
        old_token = db.session.get(Location, lab_id).qr_token
    edit_resp = client.post(
        f"/admin/locations/{lab_id}/edit",
        data={
            "name": "Computer Lab 2 (Updated)",
            "building": "Academic Block A",
            "floor": "3rd Floor",
            "default_department_id": str(it_id),
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    with app.app_context():
        updated = db.session.get(Location, lab_id)
        assert updated.name == "Computer Lab 2 (Updated)"
        assert updated.qr_token == old_token


def test_qr_login_redirect_prefill_department_filtering_and_source(client, app):
    with app.app_context():
        it_dept = Department.query.filter_by(code="IT").first()
        loc = Location(
            name="Server Room Corridor",
            building="Tech Block",
            floor="Ground",
            default_department_id=it_dept.id,
            is_active=True,
        )
        db.session.add(loc)
        db.session.commit()
        token = loc.qr_token
        it_cat = Category.query.filter_by(name="Wi-Fi Down").first()
        mnt_cat = Category.query.filter_by(name="Water Leakage").first()
        it_cat_id, mnt_cat_id = it_cat.id, mnt_cat.id

    # 1. Unauthenticated scan -> redirects to /login?next=/complaints/qr/<token>
    unauth = client.get(f"/complaints/qr/{token}", follow_redirects=False)
    assert unauth.status_code == 302
    assert "/login" in unauth.headers["Location"]
    assert f"/complaints/qr/{token}" in unquote(unauth.headers["Location"])

    # 2. Logging in using the exact redirect URL returns student straight to the QR form
    login_resp = client.post(
        unauth.headers["Location"],
        data={"email": "stu@campus.edu", "password": "Pass@123"},
        follow_redirects=False,
    )
    assert login_resp.status_code == 302
    assert login_resp.headers["Location"].endswith(f"/complaints/qr/{token}")

    # 3. QR form pre-fills locked location & IT dept, and excludes Maintenance categories
    qr_page = client.get(f"/complaints/qr/{token}")
    assert qr_page.status_code == 200
    assert b"Server Room Corridor" in qr_page.data
    assert b"IT &amp; Network" in qr_page.data
    assert b"Wi-Fi Down" in qr_page.data
    assert b"Water Leakage" not in qr_page.data

    # 4. Tampering with a category from Maintenance department must be rejected
    tamper = client.post(
        f"/complaints/qr/{token}",
        data={
            "title": "Tampered category test",
            "category_id": str(mnt_cat_id),
            "priority": "High",
            "description": "Trying to inject a category from another department.",
        },
        follow_redirects=False,
    )
    assert tamper.status_code in (200, 400)
    with app.app_context():
        assert Complaint.query.count() == 0

    # 5. Valid QR submission sets submission_source='qr' and locks location/department
    submit_qr = client.post(
        f"/complaints/qr/{token}",
        data={
            "title": "AP blinking red in corridor",
            "category_id": str(it_cat_id),
            "priority": "High",
            "description": "Access point near Server Room Corridor has no Wi-Fi signal.",
        },
        follow_redirects=False,
    )
    assert submit_qr.status_code == 302
    with app.app_context():
        c = Complaint.query.first()
        assert c is not None
        assert c.submission_source == "qr"
        assert c.location.qr_token == token
        assert c.department.code == "IT"


def test_invalid_and_inactive_qr_tokens_rejected(client, app):
    login(client, "stu@campus.edu")

    # Invalid token -> 404
    invalid = client.get("/complaints/qr/nonexistent-token-999")
    assert invalid.status_code == 404
    assert b"Invalid QR Code" in invalid.data

    # Deactivated location -> 403
    with app.app_context():
        it_dept = Department.query.filter_by(code="IT").first()
        loc = Location(
            name="Old Annex",
            default_department_id=it_dept.id,
            is_active=False,
        )
        db.session.add(loc)
        db.session.commit()
        token = loc.qr_token

    inactive = client.get(f"/complaints/qr/{token}")
    assert inactive.status_code == 403
    assert b"Inactive QR Location" in inactive.data
