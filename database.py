"""
Database layer for the Leave Manager application using Python's built-in sqlite3.
Handles schema initialization, demo user seeding, login attempt tracking,
and leave request persistence.
"""

import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from werkzeug.security import generate_password_hash

from leave_rules import INITIAL_LEAVE_BALANCE, calculate_leave_days, parse_iso_date


def get_db_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection with Row access and foreign key enforcement."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_database(db_path: str) -> None:
    """Create database tables if they do not exist and seed default users."""
    conn = get_db_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('employee', 'manager')),
                leave_balance INTEGER NOT NULL DEFAULT 12
            );

            CREATE TABLE IF NOT EXISTS login_attempts (
                username TEXT PRIMARY KEY,
                failed_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS leave_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                from_date TEXT NOT NULL,
                to_date TEXT NOT NULL,
                num_days INTEGER NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK (status IN ('Pending', 'Approved', 'Rejected')),
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )

        # Seed default employee and manager accounts if the users table is empty
        existing_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if existing_count == 0:
            default_users = [
                (
                    "alice",
                    generate_password_hash("password123"),
                    "Alice Johnson",
                    "employee",
                    INITIAL_LEAVE_BALANCE,
                ),
                (
                    "bob",
                    generate_password_hash("password123"),
                    "Bob Williams",
                    "employee",
                    INITIAL_LEAVE_BALANCE,
                ),
                (
                    "manager",
                    generate_password_hash("manager123"),
                    "Sarah Connor (Manager)",
                    "manager",
                    0,
                ),
            ]
            conn.executemany(
                """
                INSERT INTO users (username, password_hash, full_name, role, leave_balance)
                VALUES (?, ?, ?, ?, ?)
                """,
                default_users,
            )

        conn.commit()
    finally:
        conn.close()


def get_user_by_username(db_path: str, username: str) -> Optional[Dict[str, Any]]:
    """Fetch a user record by username."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(db_path: str, user_id: int) -> Optional[Dict[str, Any]]:
    """Fetch a user record by primary key ID."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_failed_login_count(db_path: str, username: str) -> int:
    """Return the number of consecutive failed login attempts for a username."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT failed_count FROM login_attempts WHERE username = ?", (username,)
        ).fetchone()
        return int(row["failed_count"]) if row else 0
    finally:
        conn.close()


def increment_failed_login_count(db_path: str, username: str) -> int:
    """Increment and return the failed login count for a username."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT failed_count FROM login_attempts WHERE username = ?", (username,)
        ).fetchone()
        new_count = (int(row["failed_count"]) + 1) if row else 1
        conn.execute(
            """
            INSERT INTO login_attempts (username, failed_count)
            VALUES (?, ?)
            ON CONFLICT(username) DO UPDATE SET failed_count = excluded.failed_count
            """,
            (username, new_count),
        )
        conn.commit()
        return new_count
    finally:
        conn.close()


def reset_failed_login_count(db_path: str, username: str) -> None:
    """Reset the failed login counter for a username after a successful login."""
    conn = get_db_connection(db_path)
    try:
        conn.execute("DELETE FROM login_attempts WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()


def get_employee_requests(db_path: str, user_id: int) -> List[Dict[str, Any]]:
    """Return all leave requests submitted by a specific employee, newest first."""
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT * FROM leave_requests
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_leave_request(
    db_path: str,
    user_id: int,
    from_date: str,
    to_date: str,
    num_days: int,
    reason: str,
) -> int:
    """Insert a new Pending leave request and return its generated ID."""
    conn = get_db_connection(db_path)
    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        cursor = conn.execute(
            """
            INSERT INTO leave_requests (user_id, from_date, to_date, num_days, reason, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'Pending', ?)
            """,
            (user_id, from_date, to_date, num_days, reason, timestamp),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_requests_for_manager(db_path: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Fetch leave requests with employee details for the manager dashboard.
    Returns (pending_requests, reviewed_requests).
    """
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                lr.id,
                lr.user_id,
                u.full_name AS employee_name,
                u.username AS employee_username,
                u.leave_balance AS employee_balance,
                lr.from_date,
                lr.to_date,
                lr.num_days,
                lr.reason,
                lr.status,
                lr.created_at,
                lr.reviewed_at
            FROM leave_requests lr
            JOIN users u ON lr.user_id = u.id
            ORDER BY lr.id DESC
            """
        ).fetchall()

        all_rows = [dict(r) for r in rows]
        pending = [r for r in all_rows if r["status"] == "Pending"]
        reviewed = [r for r in all_rows if r["status"] != "Pending"]
        return pending, reviewed
    finally:
        conn.close()


def process_leave_decision(
    db_path: str, request_id: int, decision: str
) -> Tuple[bool, str]:
    """
    Approve or reject a pending leave request inside a single transaction.
    On approval:
      - Re-calculates leave days excluding Sundays.
      - Blocks approval if days exceed the employee's current leave balance.
      - Deducts leave days from the employee's balance and marks status Approved.
    On rejection:
      - Marks status Rejected without altering the employee's balance.
    """
    if decision not in ("approve", "reject"):
        return False, "Invalid action requested."

    conn = get_db_connection(db_path)
    try:
        req = conn.execute(
            """
            SELECT lr.*, u.full_name AS employee_name, u.leave_balance
            FROM leave_requests lr
            JOIN users u ON lr.user_id = u.id
            WHERE lr.id = ?
            """,
            (request_id,),
        ).fetchone()

        if req is None:
            return False, "Leave request not found."

        if req["status"] != "Pending":
            return False, f"Request #{request_id} has already been {req['status'].lower()}."

        reviewed_at = datetime.now().strftime("%Y-%m-%d %H:%M")

        if decision == "reject":
            conn.execute(
                """
                UPDATE leave_requests
                SET status = 'Rejected', reviewed_at = ?
                WHERE id = ?
                """,
                (reviewed_at, request_id),
            )
            conn.commit()
            return (
                True,
                f"Rejected leave request #{request_id} for {req['employee_name']}.",
            )

        # Re-verify leave days excluding Sundays before approving
        from_date = parse_iso_date(req["from_date"])
        to_date = parse_iso_date(req["to_date"])
        if from_date is None or to_date is None:
            return False, "Stored leave dates are invalid."

        leave_days = calculate_leave_days(from_date, to_date)
        current_balance = int(req["leave_balance"])

        if leave_days > current_balance:
            return (
                False,
                (
                    f"Approval blocked: {req['employee_name']} requested {leave_days} day(s), "
                    f"which exceeds their remaining balance of {current_balance} day(s)."
                ),
            )

        conn.execute(
            "UPDATE users SET leave_balance = leave_balance - ? WHERE id = ?",
            (leave_days, req["user_id"]),
        )
        conn.execute(
            """
            UPDATE leave_requests
            SET status = 'Approved', num_days = ?, reviewed_at = ?
            WHERE id = ?
            """,
            (leave_days, reviewed_at, request_id),
        )
        conn.commit()
        return (
            True,
            (
                f"Approved leave request #{request_id} for {req['employee_name']} "
                f"({leave_days} day(s) deducted)."
            ),
        )
    finally:
        conn.close()
