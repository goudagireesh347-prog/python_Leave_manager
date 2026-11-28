"""
Main Flask application for the Leave Manager web app.
Contains route handlers, authentication/session management, and role guards.
All HTML presentation is kept separate in the templates/ directory.
"""

import os
from datetime import date
from functools import wraps
from typing import Callable, Optional
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from database import (
    create_leave_request,
    get_employee_requests,
    get_failed_login_count,
    get_requests_for_manager,
    get_user_by_id,
    get_user_by_username,
    increment_failed_login_count,
    init_database,
    process_leave_decision,
    reset_failed_login_count,
)
from leave_rules import MAX_FAILED_LOGIN_ATTEMPTS, validate_leave_application


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "leave_manager.db")


def create_app(test_config: Optional[dict] = None) -> Flask:
    """Create and configure the Flask application instance."""
    flask_app = Flask(__name__)
    flask_app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "leave-manager-exam-secret-key"),
        DATABASE=DEFAULT_DB_PATH,
    )

    if test_config:
        flask_app.config.update(test_config)

    init_database(flask_app.config["DATABASE"])

    def get_db_path() -> str:
        return flask_app.config["DATABASE"]

    # ------------------------------------------------------------------
    # Access Control Decorators
    # ------------------------------------------------------------------

    def login_required(view_func: Callable) -> Callable:
        """Ensure only authenticated users can access protected routes."""

        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id:
                flash("Please log in to access this page.", "error")
                return redirect(url_for("login"))

            user = get_user_by_id(get_db_path(), user_id)
            if user is None:
                session.clear()
                flash("Your session is no longer valid. Please log in again.", "error")
                return redirect(url_for("login"))

            return view_func(*args, **kwargs)

        return wrapped_view

    def role_required(required_role: str) -> Callable:
        """Restrict a route to users with a specific role ('employee' or 'manager')."""

        def decorator(view_func: Callable) -> Callable:
            @wraps(view_func)
            def wrapped_view(*args, **kwargs):
                current_role = session.get("role")
                if current_role != required_role:
                    if required_role == "employee" and current_role == "manager":
                        message = "Managers cannot apply for leave or access the employee leave portal."
                        fallback_url = url_for("manager_dashboard")
                    else:
                        message = "You do not have permission to access this page."
                        fallback_url = url_for("employee_dashboard")
                    return (
                        render_template(
                            "error.html",
                            error_title="Access Denied",
                            error_message=message,
                            back_url=fallback_url,
                        ),
                        403,
                    )
                return view_func(*args, **kwargs)

            return wrapped_view

        return decorator

    # ------------------------------------------------------------------
    # Response Headers (Prevent stale cached pages after logout)
    # ------------------------------------------------------------------

    @flask_app.after_request
    def add_no_cache_headers(response):
        """Prevent browsers from caching authenticated pages across logout."""
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

    # ------------------------------------------------------------------
    # Authentication Routes
    # ------------------------------------------------------------------

    @flask_app.route("/")
    def index():
        """Redirect visitors to their role dashboard if logged in, otherwise to login."""
        if "user_id" in session:
            if session.get("role") == "manager":
                return redirect(url_for("manager_dashboard"))
            return redirect(url_for("employee_dashboard"))
        return redirect(url_for("login"))

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        """Handle user login with 3-strike brute-force lock protection."""
        if "user_id" in session:
            return redirect(url_for("index"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            db_path = get_db_path()

            if not username or not password:
                flash("Please enter both username and password.", "error")
                return render_template("login.html", entered_username=username), 400

            # Block login immediately once 3 failed attempts have been recorded
            failed_count = get_failed_login_count(db_path, username)
            if failed_count >= MAX_FAILED_LOGIN_ATTEMPTS:
                flash(
                    "Login blocked: This account has exceeded 3 failed login attempts.",
                    "error",
                )
                return render_template("login.html", entered_username=username), 403

            user = get_user_by_username(db_path, username)
            if user and check_password_hash(user["password_hash"], password):
                reset_failed_login_count(db_path, username)
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["full_name"] = user["full_name"]
                session["role"] = user["role"]

                flash(f"Welcome back, {user['full_name']}!", "success")
                if user["role"] == "manager":
                    return redirect(url_for("manager_dashboard"))
                return redirect(url_for("employee_dashboard"))

            # Record failed login attempt and notify remaining attempts or lock
            new_failed_count = increment_failed_login_count(db_path, username)
            if new_failed_count >= MAX_FAILED_LOGIN_ATTEMPTS:
                flash(
                    "Invalid username or password. Login is now blocked after 3 failed attempts.",
                    "error",
                )
                return render_template("login.html", entered_username=username), 403

            remaining = MAX_FAILED_LOGIN_ATTEMPTS - new_failed_count
            flash(
                f"Invalid username or password. {remaining} attempt(s) remaining before login is blocked.",
                "error",
            )
            return render_template("login.html", entered_username=username), 401

        return render_template("login.html", entered_username="")

    @flask_app.route("/logout", methods=["GET", "POST"])
    def logout():
        """End the current user session and return to the login page."""
        session.clear()
        flash("You have been logged out successfully.", "info")
        return redirect(url_for("login"))

    # ------------------------------------------------------------------
    # Employee Routes
    # ------------------------------------------------------------------

    @flask_app.route("/employee/dashboard")
    @login_required
    @role_required("employee")
    def employee_dashboard():
        """Display the employee's leave balance, quick apply form, and leave request history."""
        db_path = get_db_path()
        user = get_user_by_id(db_path, session["user_id"])
        requests_history = get_employee_requests(db_path, user["id"])
        return render_template(
            "employee_dashboard.html",
            user=user,
            leave_requests=requests_history,
            today_iso=date.today().isoformat(),
        )

    @flask_app.route("/employee/apply", methods=["GET", "POST"])
    @login_required
    @role_required("employee")
    def apply_leave():
        """Allow an employee to submit a new leave request with full rule validation."""
        db_path = get_db_path()
        user = get_user_by_id(db_path, session["user_id"])

        if request.method == "POST":
            from_date_str = request.form.get("from_date", "").strip()
            to_date_str = request.form.get("to_date", "").strip()
            reason = request.form.get("reason", "").strip()

            existing_requests = get_employee_requests(db_path, user["id"])
            is_valid, error_msg, parsed_from, parsed_to, leave_days = (
                validate_leave_application(
                    from_date_str=from_date_str,
                    to_date_str=to_date_str,
                    reason=reason,
                    existing_requests=existing_requests,
                )
            )

            if not is_valid:
                flash(error_msg, "error")
                return (
                    render_template(
                        "apply_leave.html",
                        user=user,
                        today_iso=date.today().isoformat(),
                        form_data={
                            "from_date": from_date_str,
                            "to_date": to_date_str,
                            "reason": reason,
                        },
                    ),
                    400,
                )

            create_leave_request(
                db_path=db_path,
                user_id=user["id"],
                from_date=parsed_from.isoformat(),
                to_date=parsed_to.isoformat(),
                num_days=leave_days,
                reason=reason,
            )
            flash(
                f"Leave request submitted ({leave_days} leave day(s), excluding Sundays). Status: Pending.",
                "success",
            )
            return redirect(url_for("employee_dashboard"))

        return render_template(
            "apply_leave.html",
            user=user,
            today_iso=date.today().isoformat(),
            form_data={"from_date": "", "to_date": "", "reason": ""},
        )

    # ------------------------------------------------------------------
    # Manager Routes
    # ------------------------------------------------------------------

    @flask_app.route("/manager/dashboard")
    @login_required
    @role_required("manager")
    def manager_dashboard():
        """Display all pending leave requests and previously reviewed requests for the manager."""
        db_path = get_db_path()
        user = get_user_by_id(db_path, session["user_id"])
        pending_requests, reviewed_requests = get_requests_for_manager(db_path)
        return render_template(
            "manager_dashboard.html",
            user=user,
            pending_requests=pending_requests,
            reviewed_requests=reviewed_requests,
        )

    @flask_app.route("/manager/action/<int:request_id>", methods=["POST"])
    @login_required
    @role_required("manager")
    def manager_action(request_id: int):
        """Approve or reject a pending leave request, enforcing balance and Sunday rules."""
        decision = request.form.get("decision", "").strip().lower()
        success, message = process_leave_decision(
            get_db_path(), request_id=request_id, decision=decision
        )
        flash(message, "success" if success else "error")
        return redirect(url_for("manager_dashboard"))

    return flask_app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
