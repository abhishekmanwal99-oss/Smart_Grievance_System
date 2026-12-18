import pytest
from app import create_app
from config import Config
from extensions import db
from models import Department, User


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        dept = Department(name="IT & Network", code="IT", hod_response_hours=24)
        db.session.add(dept)
        db.session.flush()

        admin = User(
            full_name="System Admin",
            email="admin@campus.edu",
            identifier="ADMIN-001",
            role="admin",
            is_active=True,
        )
        admin.set_password("Admin@123")

        student = User(
            full_name="Asha Verma",
            email="asha@student.edu",
            identifier="MCA202501",
            role="student",
            is_active=True,
        )
        student.set_password("Student@123")

        officer = User(
            full_name="Ravi Kumar",
            email="ravi@campus.edu",
            identifier="EMP-101",
            role="officer",
            department_id=dept.id,
            is_active=True,
        )
        officer.set_password("Officer@123")

        hod = User(
            full_name="Dr. Meera Nair",
            email="hod.it@campus.edu",
            identifier="EMP-010",
            role="hod",
            department_id=dept.id,
            is_active=True,
        )
        hod.set_password("Hod@123")

        db.session.add_all([admin, student, officer, hod])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )


def logout(client):
    return client.post("/logout", follow_redirects=False)


def test_phase1_health_preserved(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["sla_demo_mode_enabled"] is False


def test_unauthenticated_redirects_to_login(client):
    for path in [
        "/student/dashboard",
        "/officer/dashboard",
        "/hod/dashboard",
        "/admin/dashboard",
        "/admin/users",
    ]:
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert "/login" in resp.headers["Location"]


def test_student_self_registration_and_password_hashing(client, app):
    resp = client.post(
        "/register",
        data={
            "full_name": "Rohan Sharma",
            "email": "rohan@student.edu",
            "phone": "9876543210",
            "identifier": "MCA202502",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    with app.app_context():
        user = User.query.filter_by(email="rohan@student.edu").first()
        assert user is not None
        assert user.role == "student"
        assert user.password_hash != "Password123"
        assert user.check_password("Password123") is True


def test_invalid_login_rejected(client):
    resp = client.post(
        "/login",
        data={"email": "asha@student.edu", "password": "WrongPassword"},
        follow_redirects=True,
    )
    assert resp.status_code == 401
    assert b"Invalid email address or password" in resp.data


@pytest.mark.parametrize(
    "email,password,own_url,forbidden_urls",
    [
        (
            "asha@student.edu",
            "Student@123",
            "/student/dashboard",
            ["/officer/dashboard", "/hod/dashboard", "/admin/dashboard", "/admin/users"],
        ),
        (
            "ravi@campus.edu",
            "Officer@123",
            "/officer/dashboard",
            ["/student/dashboard", "/hod/dashboard", "/admin/dashboard", "/admin/users"],
        ),
        (
            "hod.it@campus.edu",
            "Hod@123",
            "/hod/dashboard",
            ["/student/dashboard", "/officer/dashboard", "/admin/dashboard", "/admin/users"],
        ),
        (
            "admin@campus.edu",
            "Admin@123",
            "/admin/dashboard",
            ["/student/dashboard", "/officer/dashboard", "/hod/dashboard"],
        ),
    ],
)
def test_role_login_and_cross_role_access_blocked(
    client, email, password, own_url, forbidden_urls
):
    resp = login(client, email, password)
    assert resp.status_code == 302
    assert own_url in resp.headers["Location"]

    own_page = client.get(own_url)
    assert own_page.status_code == 200

    for blocked in forbidden_urls:
        denied = client.get(blocked)
        assert denied.status_code == 403

    out = logout(client)
    assert out.status_code == 302
    assert "/login" in out.headers["Location"]


def test_admin_creates_officer_and_hod_and_deactivates_user(client, app):
    login(client, "admin@campus.edu", "Admin@123")

    with app.app_context():
        dept = Department.query.filter_by(code="IT").first()
        dept_id = dept.id

    resp = client.post(
        "/admin/users",
        data={
            "full_name": "Kiran Patel",
            "email": "kiran.officer@campus.edu",
            "phone": "9123456780",
            "identifier": "EMP-205",
            "role": "officer",
            "department_id": str(dept_id),
            "password": "Staff@123",
            "confirm_password": "Staff@123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"OFFICER account created for Kiran Patel" in resp.data

    with app.app_context():
        kiran = User.query.filter_by(email="kiran.officer@campus.edu").first()
        assert kiran is not None
        assert kiran.role == "officer"
        assert kiran.department_id == dept_id
        kiran_id = kiran.id

    # Deactivate Kiran and confirm login is blocked
    toggle_resp = client.post(f"/admin/users/{kiran_id}/toggle", follow_redirects=True)
    assert toggle_resp.status_code == 200
    assert b"deactivated" in toggle_resp.data

    logout(client)
    blocked_login = login(client, "kiran.officer@campus.edu", "Staff@123")
    assert blocked_login.status_code == 403
    assert b"deactivated" in blocked_login.data
