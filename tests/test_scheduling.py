"""Scheduling engine: per-doctor calendars, waitlist, leave, and slot integrity."""
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from app import receptionist
from app.database import get_sqlite_connection


def _future_date(min_days=2):
    """A future date that is not a Sunday (clinic closed)."""
    d = date.today() + timedelta(days=min_days)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return str(d)


def _insert_appointment(doctor_id, when, status, phone="919000000001", name="Test"):
    conn = get_sqlite_connection()
    try:
        conn.execute(
            """
            INSERT INTO appointments
                (patient_name, patient_phone, doctor_name, appointment_time, status, doctor_id)
            VALUES (?, ?, 'Dr', ?, ?, ?)
            """,
            (name, phone, when, status, doctor_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_book_appointment_succeeds_and_hides_slot(fresh_db):
    d = _future_date()
    ok, msg = receptionist.book_appointment("Asha", "919812345670", d, "10:00", doctor_id=1)
    assert ok is True
    assert "confirmed" in msg.lower() or "✅" in msg
    assert "10:00" not in receptionist.get_available_slots(d, doctor_id=1)


def test_second_booking_same_doctor_slot_waitlists(fresh_db):
    d = _future_date()
    ok1, _ = receptionist.book_appointment("Asha", "919812345670", d, "10:00", doctor_id=1)
    ok2, msg2 = receptionist.book_appointment("Ravi", "919812345671", d, "10:00", doctor_id=1)
    assert ok1 is True
    assert ok2 is False
    assert "waitlist" in msg2.lower()

    conn = get_sqlite_connection()
    n = conn.execute("SELECT COUNT(*) FROM waitlist WHERE status='waiting'").fetchone()[0]
    conn.close()
    assert n == 1


def test_two_doctors_can_share_the_same_time(fresh_db):
    d = _future_date()
    ok1, _ = receptionist.book_appointment("Asha", "919812345670", d, "10:00", doctor_id=1)
    ok2, _ = receptionist.book_appointment("Ravi", "919812345671", d, "10:00", doctor_id=2)
    assert (ok1, ok2) == (True, True)
    # Each doctor's calendar is independent.
    assert "10:00" not in receptionist.get_available_slots(d, doctor_id=1)
    assert "10:00" not in receptionist.get_available_slots(d, doctor_id=2)


def test_partial_unique_index_blocks_double_confirmed(fresh_db):
    when = "2030-01-02 10:00:00"
    _insert_appointment(1, when, "confirmed")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_appointment(1, when, "confirmed", phone="919000000002", name="Other")
    # A cancelled row may share the slot so it can be rebooked.
    _insert_appointment(1, when, "cancelled", phone="919000000003", name="Cancelled")


def test_cancelling_frees_slot_and_backfills_waitlist(fresh_db):
    d = _future_date()
    receptionist.book_appointment("Asha", "919812345670", d, "11:00", doctor_id=1)
    receptionist.book_appointment("Ravi", "919812345671", d, "11:00", doctor_id=1)  # waitlisted

    cancellation = receptionist.cancel_patient_appointment("919812345670")
    assert "cancelled" in cancellation.lower()
    # After auto-backfill, the freed slot is taken by the promoted waitlist candidate.
    assert "11:00" not in receptionist.get_available_slots(d, doctor_id=1)

    conn = get_sqlite_connection()
    status = conn.execute("SELECT status FROM waitlist LIMIT 1").fetchone()[0]
    conn.close()
    assert status == "promoted"


def test_doctor_leave_is_per_doctor(fresh_db):
    d = _future_date()
    from app.doctor_router import block_doctor_date

    result = block_doctor_date(d, doctor_id=1)
    assert d in result
    assert receptionist.get_available_slots(d, doctor_id=1) == []
    assert receptionist.get_available_slots(d, doctor_id=2) != []

    conn = get_sqlite_connection()
    row = conn.execute("SELECT doctor_id FROM blocked_dates WHERE blocked_date = ?", (d,)).fetchone()
    conn.close()
    assert row["doctor_id"] == 1


def test_sunday_is_closed(fresh_db):
    d = date.today() + timedelta(days=1)
    while d.weekday() != 6:
        d += timedelta(days=1)
    blocked, reason = receptionist.is_date_blocked(str(d))
    assert blocked is True
    assert "sunday" in reason.lower()


def test_out_of_hours_slot_rejected(fresh_db):
    today = str(date.today())
    ok, msg = receptionist.book_appointment("Asha", "919812345670", today, "00:30", doctor_id=1)
    assert ok is False
    assert "working hours" in msg.lower()
