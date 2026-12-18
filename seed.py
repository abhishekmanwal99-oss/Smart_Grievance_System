from app import create_app
from extensions import db
from models import Category, Department, Location, SLAConfig, User
from services.qr_service import ensure_all_location_qrs


def seed_database():
    """Create database tables and insert initial SLA configs, departments, categories, and Admin."""
    app = create_app()

    with app.app_context():
        # Create all tables defined in models/models.py
        db.create_all()

        # 1. Seed SLA configurations (High: 24h, Medium: 3 days, Low: 7 days, Warning: 75%)
        sla_defaults = [
            {"priority": "High", "resolution_hours": 24, "warning_percentage": 75},
            {"priority": "Medium", "resolution_hours": 72, "warning_percentage": 75},
            {"priority": "Low", "resolution_hours": 168, "warning_percentage": 75},
        ]
        for item in sla_defaults:
            existing_sla = SLAConfig.query.filter_by(priority=item["priority"]).first()
            if not existing_sla:
                db.session.add(SLAConfig(**item))

        # 2. Seed sample campus departments
        departments_data = [
            {"name": "IT & Network", "code": "IT", "hod_response_hours": 24},
            {"name": "Hostel & Accommodation", "code": "HST", "hod_response_hours": 24},
            {"name": "Maintenance & Electrical", "code": "MNT", "hod_response_hours": 24},
            {"name": "Library Services", "code": "LIB", "hod_response_hours": 24},
            {"name": "Academics & Examination", "code": "ACD", "hod_response_hours": 24},
        ]
        dept_map = {}
        for dept_info in departments_data:
            dept = Department.query.filter_by(code=dept_info["code"]).first()
            if not dept:
                dept = Department(**dept_info)
                db.session.add(dept)
                db.session.flush()  # Assigns dept.id before committing
            dept_map[dept.code] = dept

        # 3. Seed sample issue categories mapped to departments
        categories_data = [
            ("Wi-Fi / Internet Down", "IT", "High"),
            ("Lab Computer Hardware Issue", "IT", "Medium"),
            ("Water Supply / Leakage", "MNT", "High"),
            ("Electrical / Lighting Issue", "MNT", "Medium"),
            ("Hostel Room / Furniture Repair", "HST", "Medium"),
            ("Cleanliness & Housekeeping", "HST", "Low"),
            ("Book / Journal Availability", "LIB", "Low"),
            ("Hall Ticket / Exam Record Query", "ACD", "Medium"),
        ]
        for cat_name, dept_code, priority in categories_data:
            dept = dept_map[dept_code]
            existing_cat = Category.query.filter_by(
                name=cat_name, department_id=dept.id
            ).first()
            if not existing_cat:
                db.session.add(
                    Category(
                        name=cat_name,
                        department_id=dept.id,
                        default_priority=priority,
                    )
                )

        # 4. Seed sample campus locations (QR tokens generated automatically; QR routes come in Phase 4)
        locations_data = [
            ("Computer Lab 1", "Academic Block A", "2nd Floor", "IT"),
            ("Boys Hostel Wing A", "Hostel Block A", "2nd Floor", "HST"),
            ("Main Washroom & Water Cooler", "Academic Block B", "Ground Floor", "MNT"),
            ("Central Reading Hall", "Main Library", "1st Floor", "LIB"),
            ("Examination Cell Counter", "Admin Block", "Ground Floor", "ACD"),
        ]
        for loc_name, building, floor, dept_code in locations_data:
            dept = dept_map[dept_code]
            existing_loc = Location.query.filter_by(
                name=loc_name, default_department_id=dept.id
            ).first()
            if not existing_loc:
                db.session.add(
                    Location(
                        name=loc_name,
                        building=building,
                        floor=floor,
                        default_department_id=dept.id,
                        is_active=True,
                    )
                )

        # 5. Seed default Admin account (password hashed securely)
        admin_email = "admin@campus.edu"
        existing_admin = User.query.filter_by(email=admin_email).first()
        if not existing_admin:
            admin_user = User(
                full_name="System Administrator",
                email=admin_email,
                phone="9999999999",
                identifier="ADMIN-001",
                role="admin",
                is_active=True,
            )
            admin_user.set_password("Admin@123")
            db.session.add(admin_user)

        db.session.commit()
        ensure_all_location_qrs()
        print("Database initialized and seeded successfully!")
        print(f"SQLite file: {app.config['SQLALCHEMY_DATABASE_URI']}")
        print("Default Admin -> email: admin@campus.edu | password: Admin@123")


if __name__ == "__main__":
    seed_database()
