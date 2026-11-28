# Leave Manager

A simple, rule-driven web application built with **Python (Flask)** and **SQLite** to manage employee leave applications and manager approvals.

## Features

- **Authentication & Session Security**
  - Login page with password hashing (`werkzeug.security`).
  - Account login is automatically **blocked after 3 consecutive failed attempts**.
  - Protected routes (`@login_required`) redirect unauthenticated users to `/login`.
  - Logout clears the session and sets `no-store` cache headers.
- **Employee Leave Management**
  - Every employee starts with a **12-day leave balance**.
  - Employee dashboard displays remaining leave balance, quick application form, and full request history (`Pending`, `Approved`, `Rejected`).
- **Automated Leave Rules**
  - Rejects empty reasons, past `from_date`, `to_date` earlier than `from_date`, and Sunday-only ranges.
  - Blocks requests that overlap with existing `Pending` or `Approved` leave requests.
  - **Sundays are excluded** when counting leave days.
- **Manager Approval & Role Separation**
  - Manager dashboard lists all pending requests with employee name, dates, leave days (excluding Sundays), and current balance.
  - Blocks approval if requested days exceed the employee's remaining balance; deducts balance atomically on approval.
  - Managers **cannot apply for leave** (blocked in both UI and backend with `403 Forbidden`).

## Project Structure

```text
leave_manager/
├── app.py                            # Flask routes, session & role decorators
├── database.py                       # SQLite schema, seeding, and transactions
├── leave_rules.py                    # Pure Python validation & Sunday-exclusion rules
├── tests.py                          # Automated unittest suite (9 tests)
├── requirements.txt                  # Python dependencies
├── Leave_Manager_Presentation.pptx   # 7-slide project presentation
├── static/
│   └── style.css                     # Responsive stylesheet
└── templates/                        # Jinja2 HTML templates
    ├── base.html
    ├── login.html
    ├── employee_dashboard.html
    ├── apply_leave.html
    ├── manager_dashboard.html
    └── error.html
```

## Demo Accounts

| Role     | Username  | Password      | Starting Balance |
|----------|-----------|---------------|------------------|
| Employee | `alice`   | `password123` | 12 days          |
| Employee | `bob`     | `password123` | 12 days          |
| Manager  | `manager` | `manager123`  | N/A              |

> **Note:** `leave_manager.db` is created automatically on first run. To reset demo data (or unlock a blocked demo account), delete `leave_manager.db` and restart `python app.py`.

## Setup & Run Locally

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd leave_manager
   ```
2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```
3. **Run the application**
   ```bash
   python app.py
   ```
4. Open `http://127.0.0.1:5000` in your browser.

## Run Automated Tests

```bash
python -m unittest -v tests.py
```
