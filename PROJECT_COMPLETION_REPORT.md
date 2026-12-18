# Project Completion Report & MCA Viva Guide

**Project Title:** Smart Complaint and Grievance Management System with QR-Based Reporting, SLA Monitoring and Automated Escalation  
**Programme:** MCA Semester III Mini Project  
**Tech Stack:** Python, Flask, SQLite, SQLAlchemy, Bootstrap 5, JavaScript, Chart.js, APScheduler

---

## 1. Executive Summary

All six development phases have been completed and verified. The system provides an end-to-end campus grievance resolution platform with role-segregated portals, mobile-ready QR code reporting, automated SLA tracking with chronological catch-up, multi-level escalations, real-time in-app notifications, and interactive Chart.js analytics with CSV export.

---

## 2. Implemented Features Checklist (Viva Overview)

- **Phase 1 — Foundation & Database:**
  - Modular Flask application factory (`app.py`), centralized config (`config.py`), UTC storage & IST display helpers (`utils/time_utils.py`), 8 SQLAlchemy tables (`models/models.py`), and idempotent database seeder (`seed.py`).
- **Phase 2 — Authentication, RBAC & Dashboards:**
  - Secure login/logout with CSRF (`Flask-WTF`), salted password hashing (`Werkzeug`), student self-registration, Admin-provisioned Officer/HOD accounts, `@role_required` protection (`403` cross-role denial), and 4 distinct Bootstrap 5 dashboards.
- **Phase 3 — Complaint Lifecycle, Auto-Routing & Reopening:**
  - Category-to-department auto-routing, unique ticket IDs (`CMP-YYYY-NNNN`), load-balanced Officer auto-assignment, HOD unassigned queue fallback, secure file uploads (`JPG/PNG/PDF`, 5 MB max), append-only IST audit timeline, and cycle-based reopening with mandatory reason.
- **Phase 4 — Configurable Mobile QR System:**
  - Admin QR Location CRUD, cryptographic `qr_token`s, downloadable PNG QR codes, printable QR poster cards, configurable `APP_BASE_URL` (auto-detecting LAN IP; never hardcoding `localhost`), `?next=` login redirect flow, locked location/department, department-scoped categories, and `submission_source='qr'` tracking.
- **Phase 5 — Idempotent SLA Engine, Escalation & Demo Mode:**
  - Configurable SLA rules (`High: 24h`, `Medium: 72h`, `Low: 168h`), 75% warning alerts, Level-1 HOD escalation, Level-2 Admin escalation after `hod_response_hours`, APScheduler 5-minute background checks under `threading.Lock`, sequential chronological catch-up, `event_key` deduplication, in-app notification bell, and config-gated Admin Demo Mode.
- **Phase 6 — Analytics, Reporting, Polish & Documentation:**
  - Admin (system-wide) and HOD (department-scoped) analytics dashboards with 6 Chart.js charts, IST date-range filters, CSV export with formula-injection protection, responsive UI polish, and complete documentation.

---

## 3. Security & Reliability Highlights

1. **Authentication & Authorization:** `Flask-Login` sessions, `Werkzeug` password hashes, `@role_required` decorators, and per-ticket ownership checks (`can_user_view_complaint`).
2. **CSRF & Input Safety:** Global `CSRFProtect`, WTForms field validation, SQLAlchemy parameterized queries, Jinja2 auto-escaping, `secure_filename` + UUID file prefixing, and protected attachment serving (`/complaints/<id>/attachment`).
3. **CSV Export Safety:** Leading `=`, `+`, `-`, `@` characters are escaped to prevent spreadsheet formula injection.
4. **SLA Reliability:** `Resolved`/`Closed` tickets are skipped; `event_key` uniqueness guarantees zero duplicate alerts/logs; Demo Mode is strictly disabled by default (`ENABLE_SLA_DEMO_MODE=False`) and isolated via `is_demo=True`.

---

## 4. Likely MCA Viva Questions & Quick Answers

- **Q: Why store timestamps in UTC and display them in IST?**  
  *A:* Storing UTC in SQLite avoids timezone ambiguity during SLA math (`timedelta` comparisons), while the `format_ist` Jinja filter converts every timestamp to IST (`UTC+05:30`) consistently across the UI and CSV exports.
- **Q: Why did you avoid hardcoding `localhost` in QR codes?**  
  *A:* When a mobile phone scans a `localhost` QR code, it looks for a server on the phone itself. Using `APP_BASE_URL` (with automatic LAN IP detection) lets phones on the same Wi-Fi connect directly to the Flask server.
- **Q: How do you prevent duplicate SLA notifications if the checker runs repeatedly?**  
  *A:* Three layers: a non-blocking `threading.Lock`, state flags (`warning_sent`, `escalation_level`), and database unique constraints on `event_key` (`cmp_<id>:cycle_<sla_cycle>:<event>`).
- **Q: What happens if the server was offline when both the 75% warning and SLA breach passed?**  
  *A:* The SLA evaluator uses sequential `if` stages (not `if/elif`) anchored to `warning_due_at`, `sla_due_at`, and `hod_due_at`, recording all missed events in exact chronological order in one pass.
- **Q: How does complaint reopening preserve audit history?**  
  *A:* Prior `complaint_logs` rows are append-only and never overwritten. Reopening increments `sla_cycle` and `reopen_count`, preserves `created_at` and `first_resolved_at`, and starts a fresh SLA window for the new cycle.
