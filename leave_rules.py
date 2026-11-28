"""
Business logic and validation rules for the Leave Manager application.
Kept separate from Flask routing and HTML templates for clarity and testability.
"""

from datetime import date, timedelta
from typing import Iterable, Optional, Tuple


INITIAL_LEAVE_BALANCE = 12
MAX_FAILED_LOGIN_ATTEMPTS = 3


def parse_iso_date(date_str: str) -> Optional[date]:
    """Parse a YYYY-MM-DD date string into a datetime.date object, or return None."""
    if not date_str:
        return None
    try:
        return date.fromisoformat(date_str.strip())
    except ValueError:
        return None


def calculate_leave_days(from_date: date, to_date: date) -> int:
    """
    Calculate the number of chargeable leave days between from_date and to_date (inclusive).
    Sundays (weekday() == 6) are excluded and not counted as leave days.
    """
    if to_date < from_date:
        return 0

    leave_days = 0
    current = from_date
    while current <= to_date:
        # Monday is 0 ... Saturday is 5, Sunday is 6
        if current.weekday() != 6:
            leave_days += 1
        current += timedelta(days=1)
    return leave_days


def dates_overlap(start_a: date, end_a: date, start_b: date, end_b: date) -> bool:
    """Return True if two inclusive date ranges [start_a, end_a] and [start_b, end_b] overlap."""
    return start_a <= end_b and end_a >= start_b


def validate_leave_application(
    from_date_str: str,
    to_date_str: str,
    reason: str,
    existing_requests: Iterable[dict],
    today: Optional[date] = None,
) -> Tuple[bool, Optional[str], Optional[date], Optional[date], int]:
    """
    Validate a leave application against all business rules:
      1. Dates must be valid and reason must not be empty.
      2. From date cannot be in the past.
      3. To date cannot be before from date.
      4. Selected range must include at least 1 non-Sunday leave day.
      5. Cannot overlap with an existing Pending or Approved leave request.

    Returns:
        (is_valid, error_message, parsed_from_date, parsed_to_date, calculated_days)
    """
    reference_today = today or date.today()

    from_date = parse_iso_date(from_date_str)
    to_date = parse_iso_date(to_date_str)
    cleaned_reason = (reason or "").strip()

    if from_date is None or to_date is None:
        return False, "Please enter valid From and To dates.", None, None, 0

    if not cleaned_reason:
        return False, "Please provide a reason for your leave request.", None, None, 0

    if from_date < reference_today:
        return False, "From date cannot be in the past.", None, None, 0

    if to_date < from_date:
        return False, "To date cannot be before the From date.", None, None, 0

    leave_days = calculate_leave_days(from_date, to_date)
    if leave_days == 0:
        return (
            False,
            "Selected date range contains only Sundays (0 chargeable leave days).",
            None,
            None,
            0,
        )

    # Check for overlaps against Pending or Approved requests only
    for req in existing_requests:
        if req["status"] in ("Pending", "Approved"):
            existing_from = parse_iso_date(req["from_date"])
            existing_to = parse_iso_date(req["to_date"])
            if existing_from and existing_to and dates_overlap(
                from_date, to_date, existing_from, existing_to
            ):
                return (
                    False,
                    (
                        f"Leave dates overlap with your existing {req['status'].lower()} "
                        f"request ({req['from_date']} to {req['to_date']})."
                    ),
                    None,
                    None,
                    0,
                )

    return True, None, from_date, to_date, leave_days
