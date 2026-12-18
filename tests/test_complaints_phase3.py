import io
import os
import tempfile
import pytest
from app import create_app
from config import Config
from extensions import db
from models import Category, Complaint, ComplaintLog, Department, Location, SLAConfig, User


class Phase3TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


@pytest.fixture
def app():
    with tempfile.TemporaryDirectory() as tmp_uploads:
        Phase3TestConfig.UPLOAD_FOLDER = tmp_uploads
        app = create_app(Phase3TestConfig)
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

            loc_lab = Location(
                name="Computer Lab 1",
                building="Block A",
                floor="2nd",
                default_department_id=it_dept.id,
                is_active=True,
            )
            db.session.add(loc_lab)
            db.session.flush()

            s1 = User(full_name="Student One", email="s1@campus.edu", identifier="STU-1", role="student")
            s1.set_password("Pass@123")
            s2 = User(full_name="Student Two", email="s2@campus.edu", identifier="STU-2", role="student")
            s2.set_password("Pass@123")

            off_it1 = User(
                full_name="IT Officer 1",
                email="off1@campus.edu",
                identifier="EMP-1",
                role="officer",
                department_id=it_dept.id,
            )
            off_it1.set_password("Pass@123")

            off_it2 = User(
                full_name="IT Officer 2",
                email="off2@campus.edu",
                identifier="EMP-2",
                role="officer",
                department_id=it_dept.id,
            )
            off_it2.set_password("Pass@123")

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

            db.session.add_all([s1, s2, off_it1, off_it2, hod_it, hod_lib])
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


def test_submit_auto_department_auto_assign_and_attachment(client, app):
    login(client, "s1@campus.edu")
    with app.app_context():
        cat = Category.query.filter_by(name="Wi-Fi Down").first()
        loc = Location.query.filter_by(name="Computer Lab 1").first()
        cat_id, loc_id = cat.id, loc.id

    resp = client.post(
        "/complaints/new",
        data={
            "title": "Lab 1 Wi-Fi router offline",
            "category_id": str(cat_id),
            "priority": "High",
            "location_id": str(loc_id),
            "description": "No internet access in Lab 1 since morning.",
            "attachment": (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "evidence.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/complaints/" in resp.headers["Location"]

    with app.app_context():
        c = Complaint.query.first()
        assert c is not None
        assert c.ticket_number.startswith("CMP-")
        assert c.department.code == "IT"
        assert c.status == "Assigned"
        assert c.assigned_officer is not None
        assert c.attachment_path is not None
        assert os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], c.attachment_path))
        assert [log.action_type for log in c.logs] == ["created", "assigned"]


def test_invalid_attachment_extension_rejected(client, app):
    login(client, "s1@campus.edu")
    with app.app_context():
        cat = Category.query.filter_by(name="Wi-Fi Down").first()
        cat_id = cat.id

    resp = client.post(
        "/complaints/new",
        data={
            "title": "Bad file test",
            "category_id": str(cat_id),
            "priority": "High",
            "location_id": "0",
            "description": "Testing invalid executable upload rejection.",
            "attachment": (io.BytesIO(b"MZ"), "malware.exe"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Only JPG, JPEG, PNG, and PDF files are allowed" in resp.data
    with app.app_context():
        assert Complaint.query.count() == 0


def test_no_officer_routes_to_hod_unassigned_queue_and_hod_assigns(client, app):
    # Library has HOD but 0 officers -> stays Submitted
    login(client, "s1@campus.edu")
    with app.app_context():
        cat_book = Category.query.filter_by(name="Book Unavailable").first()
        cat_id = cat_book.id

    client.post(
        "/complaints/new",
        data={
            "title": "Missing Python textbook",
            "category_id": str(cat_id),
            "priority": "Low",
            "location_id": "0",
            "description": "Reference copies are missing from shelf 4.",
        },
        follow_redirects=False,
    )

    with app.app_context():
        c = Complaint.query.first()
        assert c.status == "Submitted"
        assert c.assigned_officer_id is None
        assert c.logs[-1].action_type == "queued_hod"
        cid = c.id

    logout(client)
    login(client, "hod.lib@campus.edu")
    hod_page = client.get("/hod/dashboard?queue=unassigned")
    assert hod_page.status_code == 200
    assert b"Missing Python textbook" in hod_page.data

    # IT HOD must be blocked from viewing Library complaint
    logout(client)
    login(client, "hod.it@campus.edu")
    assert client.get(f"/complaints/{cid}").status_code == 403


def test_cross_student_and_cross_officer_access_blocked(client, app):
    login(client, "s1@campus.edu")
    with app.app_context():
        cat = Category.query.filter_by(name="Wi-Fi Down").first()
        cat_id = cat.id

    client.post(
        "/complaints/new",
        data={
            "title": "Private complaint by student 1",
            "category_id": str(cat_id),
            "priority": "High",
            "location_id": "0",
            "description": "Detailed description of student 1 issue.",
        },
        follow_redirects=False,
    )

    with app.app_context():
        c = Complaint.query.first()
        cid = c.id
        assigned_id = c.assigned_officer_id
        other_officer = User.query.filter(
            User.role == "officer", User.id != assigned_id
        ).first()
        other_officer_email = other_officer.email

    # Student 2 cannot view or reopen Student 1's complaint
    logout(client)
    login(client, "s2@campus.edu")
    assert client.get(f"/complaints/{cid}").status_code == 403
    my_list = client.get("/complaints/my")
    assert b"Private complaint by student 1" not in my_list.data

    # Unassigned Officer 2 cannot view Officer 1's assigned complaint
    logout(client)
    login(client, other_officer_email)
    assert client.get(f"/complaints/{cid}").status_code == 403


def test_full_lifecycle_reopen_preserves_audit_history_and_close(client, app):
    login(client, "s1@campus.edu")
    with app.app_context():
        cat = Category.query.filter_by(name="Wi-Fi Down").first()
        cat_id = cat.id

    client.post(
        "/complaints/new",
        data={
            "title": "Wi-Fi disconnects every 5 minutes",
            "category_id": str(cat_id),
            "priority": "High",
            "location_id": "0",
            "description": "Frequent packet drops in Lab 1.",
        },
        follow_redirects=False,
    )

    with app.app_context():
        c = Complaint.query.first()
        cid = c.id
        orig_created_at = c.created_at
        officer_email = c.assigned_officer.email

    # Officer moves Assigned -> In Progress -> Resolved
    logout(client)
    login(client, officer_email)
    r1 = client.post(
        f"/complaints/{cid}/update-status",
        data={"new_status": "In Progress", "remarks": "Inspecting access point configuration."},
        follow_redirects=True,
    )
    assert r1.status_code == 200
    assert b"In Progress" in r1.data

    r2 = client.post(
        f"/complaints/{cid}/update-status",
        data={"new_status": "Resolved", "remarks": "Replaced faulty Ethernet cable on AP."},
        follow_redirects=True,
    )
    assert r2.status_code == 200
    assert b"Resolved" in r2.data

    with app.app_context():
        c = db.session.get(Complaint, cid)
        first_resolved = c.first_resolved_at
        assert first_resolved is not None
        logs_before_reopen = [l.action_type for l in c.logs]
        assert logs_before_reopen == ["created", "assigned", "status_change", "resolved"]

    # Student attempts reopen with too-short reason -> rejected
    logout(client)
    login(client, "s1@campus.edu")
    bad_reopen = client.post(
        f"/complaints/{cid}/reopen",
        data={"reopen_reason": "Still bad"},
        follow_redirects=True,
    )
    assert b"at least 10 characters" in bad_reopen.data

    # Student reopens with valid mandatory reason
    good_reopen = client.post(
        f"/complaints/{cid}/reopen",
        data={"reopen_reason": "Connection still drops after 10 minutes of testing."},
        follow_redirects=True,
    )
    assert good_reopen.status_code == 200
    assert b"Reopened" in good_reopen.data
    assert b"IST" in good_reopen.data

    with app.app_context():
        c = db.session.get(Complaint, cid)
        assert c.status == "Reopened"
        assert c.sla_cycle == 2
        assert c.reopen_count == 1
        assert c.created_at == orig_created_at
        assert c.first_resolved_at == first_resolved
        assert [l.action_type for l in c.logs] == [
            "created",
            "assigned",
            "status_change",
            "resolved",
            "reopened",
        ]

    # Officer resolves Cycle 2 -> Student accepts & closes
    logout(client)
    login(client, officer_email)
    client.post(
        f"/complaints/{cid}/update-status",
        data={"new_status": "Resolved", "remarks": "Updated AP firmware and tested 1 hour."},
        follow_redirects=True,
    )

    logout(client)
    login(client, "s1@campus.edu")
    close_resp = client.post(
        f"/complaints/{cid}/close",
        data={"feedback": "Working smoothly now, thank you!"},
        follow_redirects=True,
    )
    assert close_resp.status_code == 200
    assert b"Closed" in close_resp.data

    with app.app_context():
        c = db.session.get(Complaint, cid)
        assert c.status == "Closed"
        assert [l.action_type for l in c.logs] == [
            "created",
            "assigned",
            "status_change",
            "resolved",
            "reopened",
            "resolved",
            "closed",
        ]
