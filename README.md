# Smart Complaint and Grievance Management System

An MCA Semester III mini project built with **Python, Flask, SQLite, Bootstrap 5, JavaScript, and Chart.js** featuring **QR-based campus complaint reporting**, **SLA monitoring**, **multi-level automated escalation**, **in-app notifications**, and **analytics dashboards**.

---

## 1. Project Overview

Traditional campus grievance handling via paper forms or unmonitored email often leads to lost complaints, manual misrouting, and missed resolution deadlines. This system automates the entire grievance lifecycle:

- Students report issues either manually or by scanning a **location-specific QR code** with their mobile phone.
- Complaints are **auto-routed to the responsible department** and load-balanced to an available Officer (or queued for the HOD if none are available).
- An **idempotent background SLA engine** monitors deadlines (`High: 24h`, `Medium: 72h`, `Low: 168h`), issues **75% warnings**, and performs **two-level automated escalations** (`Officer → HOD → Admin`).
- All database timestamps are stored consistently in **UTC** and displayed in **Indian Standard Time (IST / UTC+05:30)** in the UI and CSV exports.

---

## 2. Key Features

- **Role-Based Access Control (RBAC):** Dedicated dashboards and strict route protection for **Student**, **Officer**, **HOD**, and **Admin**.
- **QR-Based Reporting:** Admin creates campus locations and prints QR poster cards using configurable `APP_BASE_URL` (no hardcoded `localhost`). Scanning redirects unauthenticated students to Login and automatically returns them to a locked location/department form with department-filtered categories.
- **Automated Routing & Audit Trail:** Unique ticket numbers (`CMP-YYYY-NNNN`), load-balanced officer assignment, secure attachment uploads (PNG/JPG/JPEG/PDF, max 5 MB), and append-only `complaint_logs`.
- **Reopening Policy:** Students can accept & close `Resolved` tickets or reopen them with a mandatory reason, preserving all Cycle 1 history and starting a fresh SLA cycle (`sla_cycle += 1`).
- **Idempotent SLA Engine & Catch-Up:** APScheduler runs every 5 minutes under a thread lock. Sequential catch-up records missed warnings/escalations in chronological order, and unique `event_key` constraints prevent duplicate logs or notifications.
- **In-App Notification Center:** Unread badge count, navbar dropdown, mark-read actions, and notification history page.
- **Analytics & CSV Export:** Admin (system-wide) and HOD (department-scoped) dashboards with **6 Chart.js visualizations**, IST date-range filters, and formula-injection-safe CSV export.
- **Protected Admin SLA Demo Mode:** Disabled by default (`ENABLE_SLA_DEMO_MODE=False`). When enabled for viva testing, Admin can simulate warnings and escalations on isolated `[DEMO]` tickets using a virtual clock without touching real data.

---

## 3. Technology Stack

| Layer                    | Technology                                              |
| :----------------------- | :------------------------------------------------------ |
| **Backend**              | Python 3.10+, Flask 3.1, Flask-Login, Flask-WTF         |
| **Database & ORM**       | SQLite (`instance/grievance.db`), Flask-SQLAlchemy      |
| **Background Scheduler** | APScheduler (`BackgroundScheduler`)                     |
| **QR Generation**        | `qrcode` + `Pillow`                                     |
| **Frontend**             | HTML5, CSS3, Bootstrap 5.3, Bootstrap Icons, Vanilla JS |
| **Charts**               | Chart.js 4.4                                            |
| **Testing**              | `pytest`                                                |

---

## 4. Installation (VS Code / PowerShell)

1. Open the project folder `c:\Smart_Grievance_System` in VS Code.
2. Create and activate the Python virtual environment:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Initialize and seed the SQLite database (creates 8 tables, SLA rules, 5 sample departments, 8 categories, 5 campus locations with QR PNGs, and the default Admin account):
   ```powershell
   python seed.py
   ```

   - **Default Admin:** `admin@campus.edu` / `Admin@123`

_(Optional)_ Copy `.env.example` to `.env` to customize `SECRET_KEY`, `APP_BASE_URL`, or `ENABLE_SLA_DEMO_MODE`.

---

## 5. Running Instructions

### Normal Mode (Production / Standard Demo)

```powershell
.\venv\Scripts\Activate.ps1
python app.py
```

- Open **`http://127.0.0.1:5000`** in your browser.
- The server binds to `0.0.0.0:5000`. If `APP_BASE_URL` is not overridden in `.env`, it automatically detects your local Wi-Fi IP (e.g., `http://192.168.1.6:5000`) so mobile phones on the same Wi-Fi can scan QR codes directly.

### Health Check Endpoint

- Visit `http://127.0.0.1:5000/health` to verify server status, active `APP_BASE_URL`, `ENABLE_SLA_DEMO_MODE`, and UTC/IST timestamps.

---

## 6. Database Structure

SQLite database file: `instance/grievance.db` (all timestamps stored in **UTC**).

1. `departments` — Campus departments and configurable `hod_response_hours`.
2. `users` — Students, Officers, HODs, and Admins (`password_hash` via Werkzeug).
3. `locations` — QR-enabled physical points (`qr_token`, `qr_image_path`, `default_department_id`, `is_active`).
4. `categories` — Issue types mapped to a department and `default_priority`.
5. `sla_configs` — Configurable SLA resolution hours (`24`, `72`, `168`) and warning percentage (`75%`).
6. `complaints` — Core tickets with `submission_source` (`web`/`qr`), `is_demo`, `sla_cycle`, `reopen_count`, `warning_due_at`, `sla_due_at`, `escalation_level`, and escalation timestamps.
7. `complaint_logs` — Append-only audit trail with unique `event_key` deduplication.
8. `notifications` — In-app alerts with `(user_id, event_key)` uniqueness constraint.

---

## 7. User Roles

| Role        | Account Creation                  | Permissions                                                                                                                                                                |
| :---------- | :-------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Student** | Self-registration (`/register`)   | Submit web/QR complaints, track own tickets, comment, accept & close, or reopen `Resolved` tickets with a reason.                                                          |
| **Officer** | Created by Admin (`/admin/users`) | View assigned complaints, update status (`In Progress`, `Resolved`) with remarks, monitor SLA countdowns.                                                                  |
| **HOD**     | Created by Admin (`/admin/users`) | View all department complaints, assign/reassign Officers, handle Level-1 escalations, view department analytics & export CSV.                                              |
| **Admin**   | Seeded (`admin@campus.edu`)       | Manage staff/users, manage QR locations & posters, configure SLA & HOD periods, handle Level-2 escalations, view system-wide analytics & CSV, and run protected Demo Mode. |

---

## 8. Testing

Run the complete automated `pytest` suite covering authentication, RBAC, complaint lifecycle, QR flows, SLA monitoring, catch-up, idempotency, analytics, CSV export, and full end-to-end integration:

```powershell
.\venv\Scripts\Activate.ps1
python -m pytest -v
```

Test suites:

- `tests/test_auth_rbac.py` — Login, logout, registration, password hashing, RBAC (`403` cross-role protection), staff creation & deactivation.
- `tests/test_complaints_phase3.py` — Auto-routing, load-balanced assignment, HOD queue fallback, attachment validation, reopening audit preservation.
- `tests/test_qr_phase4.py` — Location CRUD, unique tokens, PNG/card generation, no `localhost`, `?next=` redirect, department filtering, invalid/inactive QR checks.
- `tests/test_sla_phase5.py` — 75% warnings (`24h`/`72h`/`168h`), Level-1/Level-2 escalation, chronological catch-up, idempotency, resolved skip, Demo Mode isolation, APScheduler config.
- `tests/test_analytics_e2e_phase6.py` — Admin/HOD analytics & scoping, IST date-range filters, CSV injection safety, and complete E2E workflow.

---

## 9. Demo Instructions (For MCA Viva)

To demonstrate live SLA warnings and escalations in 30 seconds without waiting 24–48 hours or modifying real student complaints:

1. Start the server with Demo Mode enabled in PowerShell:
   ```powershell
   $env:ENABLE_SLA_DEMO_MODE = "True"
   python app.py
   ```
2. Sign in as **Admin** (`admin@campus.edu` / `Admin@123`).
3. Open **Demo** (`/admin/sla-demo`) in the navbar.
4. Click **Create Isolated Demo Ticket** (creates a `[DEMO]` ticket excluded from real analytics).
5. Click **1. Simulate 75% Warning** → **2. Simulate HOD Escalation** → **3. Simulate Admin Escalation** (or **Simulate Missed-Check Catch-Up**).
6. Click **Inspect Timeline** to show the SLA progress card and chronological IST audit log, and open the **Notification Bell** to show live unread alerts.
7. Click **Clear Demo Data** after the demo to wipe `[DEMO]` tickets cleanly.
   ##Learning Git Branches
