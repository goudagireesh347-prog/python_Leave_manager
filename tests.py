"""
Automated test suite for Leave Manager.
Verifies login security, session protection, leave rules, Sunday exclusion,
overlap checks, manager approvals, balance enforcement, and role separation.
"""

import os
import tempfile
import unittest
from datetime import date, timedelta

from app import create_app
from leave_rules import calculate_leave_days


def next_weekday(start_date: date, target_weekday: int) -> date:
    """Return the next date on or after start_date with the given weekday (0=Mon..6=Sun)."""
    days_ahead = (target_weekday - start_date.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return start_date + timedelta(days=days_ahead)


class LeaveManagerTestCase(unittest.TestCase):
    """End-to-end tests for all Leave Manager requirements."""

    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path})
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def login(self, username: str, password: str):
        return self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=True,
        )

    def logout(self):
        return self.client.get("/logout", follow_redirects=True)

    # ------------------------------------------------------------------
    # 1. Login and Session
    # ------------------------------------------------------------------

    def test_protected_routes_require_login(self):
        for path in ("/employee/dashboard", "/employee/apply", "/manager/dashboard"):
            res = self.client.get(path, follow_redirects=False)
            self.assertEqual(res.status_code, 302)
            self.assertIn("/login", res.headers["Location"])

        res = self.client.post("/manager/action/1", data={"decision": "approve"})
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

    def test_login_blocks_after_three_failed_attempts(self):
        # Attempt 1 & 2 fail with remaining attempts notice
        res1 = self.login("alice", "wrong1")
        self.assertIn(b"2 attempt(s) remaining", res1.data)

        res2 = self.login("alice", "wrong2")
        self.assertIn(b"1 attempt(s) remaining", res2.data)

        # Attempt 3 locks the account
        res3 = self.login("alice", "wrong3")
        self.assertIn(b"blocked after 3 failed attempts", res3.data)

        # Attempt 4 with CORRECT password must still be blocked
        res4 = self.login("alice", "password123")
        self.assertEqual(res4.status_code, 403)
        self.assertIn(b"exceeded 3 failed login attempts", res4.data)

    def test_logout_ends_session(self):
        self.login("alice", "password123")
        res = self.client.get("/employee/dashboard")
        self.assertEqual(res.status_code, 200)

        self.logout()
        res_after = self.client.get("/employee/dashboard", follow_redirects=False)
        self.assertEqual(res_after.status_code, 302)
        self.assertIn("/login", res_after.headers["Location"])

    # ------------------------------------------------------------------
    # 2. Leave Balance & Sunday Calculation
    # ------------------------------------------------------------------

    def test_employee_starts_with_12_days_balance(self):
        res = self.login("alice", "password123")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"12", res.data)
        self.assertIn(b"Remaining Leave Balance", res.data)

    def test_sundays_not_counted_as_leave_days(self):
        # Mon to Sun inclusive = 7 calendar days -> 6 leave days
        monday = next_weekday(date.today(), 0)
        sunday = monday + timedelta(days=6)
        self.assertEqual(calculate_leave_days(monday, sunday), 6)

        # Single Sunday = 0 leave days
        self.assertEqual(calculate_leave_days(sunday, sunday), 0)

    # ------------------------------------------------------------------
    # 3. Applying for Leave (Validation & Overlap)
    # ------------------------------------------------------------------

    def test_apply_leave_date_validations_and_overlaps(self):
        self.login("alice", "password123")
        today = date.today()
        yesterday = today - timedelta(days=1)
        monday = next_weekday(today, 0)
        wednesday = monday + timedelta(days=2)
        tuesday = monday + timedelta(days=1)
        thursday = monday + timedelta(days=3)

        # Past date blocked
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": yesterday.isoformat(),
                "to_date": today.isoformat(),
                "reason": "Medical",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"cannot be in the past", res.data)

        # To date before From date blocked
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": wednesday.isoformat(),
                "to_date": monday.isoformat(),
                "reason": "Personal",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"cannot be before the From date", res.data)

        # Sunday-only leave blocked
        sunday = monday + timedelta(days=6)
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": sunday.isoformat(),
                "to_date": sunday.isoformat(),
                "reason": "Sunday only",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"only Sundays", res.data)

        # Empty reason blocked
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": monday.isoformat(),
                "to_date": wednesday.isoformat(),
                "reason": "   ",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"reason", res.data)

        # Valid application (Mon-Wed = 3 days)
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": monday.isoformat(),
                "to_date": wednesday.isoformat(),
                "reason": "Family trip",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Pending", res.data)

        # Overlapping Pending request blocked (Tue-Thu overlaps Mon-Wed)
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": tuesday.isoformat(),
                "to_date": thursday.isoformat(),
                "reason": "Overlap test",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"overlap", res.data)

        # Approve request #1, then verify overlapping an Approved request is also blocked
        self.logout()
        self.login("manager", "manager123")
        self.client.post("/manager/action/1", data={"decision": "approve"})
        self.logout()

        self.login("alice", "password123")
        res = self.client.post(
            "/employee/apply",
            data={
                "from_date": tuesday.isoformat(),
                "to_date": thursday.isoformat(),
                "reason": "Overlap approved test",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"overlap with your existing approved request", res.data)

    def test_employee_cannot_access_manager_dashboard(self):
        self.login("alice", "password123")
        res = self.client.get("/manager/dashboard")
        self.assertEqual(res.status_code, 403)

    # ------------------------------------------------------------------
    # 4 & 5. Approval, Balance Deduction, Rejection, Manager Restrictions
    # ------------------------------------------------------------------

    def test_manager_cannot_apply_for_leave(self):
        res = self.login("manager", "manager123")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(b"Apply for Leave", res.data)

        res_get = self.client.get("/employee/apply")
        self.assertEqual(res_get.status_code, 403)
        self.assertIn(b"Managers cannot apply for leave", res_get.data)

        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        res_post = self.client.post(
            "/employee/apply",
            data={"from_date": tomorrow, "to_date": tomorrow, "reason": "Test"},
        )
        self.assertEqual(res_post.status_code, 403)

    def test_manager_approval_blocks_excess_and_deducts_balance(self):
        # Employee applies for 8 days (covering a Sunday -> 7 leave days)
        # and another 7-day request (6 leave days) -> total 13 > 12 balance
        self.login("bob", "password123")
        mon1 = next_weekday(date.today(), 0)
        mon1_plus_7 = mon1 + timedelta(days=7)  # Mon..Mon = 8 cal days, 1 Sun = 7 leave days
        mon2 = mon1 + timedelta(days=14)
        sun2 = mon2 + timedelta(days=6)  # Mon..Sun = 7 cal days, 1 Sun = 6 leave days

        self.client.post(
            "/employee/apply",
            data={
                "from_date": mon1.isoformat(),
                "to_date": mon1_plus_7.isoformat(),
                "reason": "Vacation 1",
            },
        )
        self.client.post(
            "/employee/apply",
            data={
                "from_date": mon2.isoformat(),
                "to_date": sun2.isoformat(),
                "reason": "Vacation 2",
            },
        )
        self.logout()

        # Manager logs in and sees employee name and days
        res = self.login("manager", "manager123")
        self.assertIn(b"Bob Williams", res.data)
        self.assertIn(b"7 day(s)", res.data)
        self.assertIn(b"6 day(s)", res.data)

        # Approve request #1 (7 days): succeeds, balance becomes 12 - 7 = 5
        res_app1 = self.client.post(
            "/manager/action/1", data={"decision": "approve"}, follow_redirects=True
        )
        self.assertIn(b"7 day(s) deducted", res_app1.data)

        # Approve request #2 (6 days): blocked because 6 > remaining 5
        res_app2 = self.client.post(
            "/manager/action/2", data={"decision": "approve"}, follow_redirects=True
        )
        self.assertIn(b"Approval blocked", res_app2.data)

        # Reject request #2: succeeds, balance remains 5
        res_rej2 = self.client.post(
            "/manager/action/2", data={"decision": "reject"}, follow_redirects=True
        )
        self.assertIn(b"Rejected leave request #2", res_rej2.data)
        self.logout()

        # Bob logs back in: sees updated balance of 5 and Approved + Rejected statuses
        res_bob = self.login("bob", "password123")
        self.assertIn(b"5 <small>days</small>", res_bob.data)
        self.assertIn(b"Approved", res_bob.data)
        self.assertIn(b"Rejected", res_bob.data)

        # Overlapping a Rejected request MUST be allowed
        res_reapply = self.client.post(
            "/employee/apply",
            data={
                "from_date": mon2.isoformat(),
                "to_date": (mon2 + timedelta(days=2)).isoformat(),
                "reason": "Shorter trip",
            },
            follow_redirects=True,
        )
        self.assertEqual(res_reapply.status_code, 200)
        self.assertIn(b"Leave request submitted", res_reapply.data)


if __name__ == "__main__":
    unittest.main()
