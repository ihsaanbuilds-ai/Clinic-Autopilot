"""Post-consultation check-ins and the Google-review funnel."""
from datetime import date, timedelta

from app.database import get_sqlite_connection
from app.followup_engine import dispatch_post_consultation_followups, handle_feedback_response


def _add_completed_appointment(appt_id, phone, name, when):
    conn = get_sqlite_connection()
    conn.execute(
        """
        INSERT INTO appointments
            (id, patient_name, patient_phone, doctor_name, appointment_time, status, doctor_id)
        VALUES (?, ?, ?, 'Dr', ?, 'confirmed', 1)
        """,
        (appt_id, name, phone, when),
    )
    conn.commit()
    conn.close()


def test_dispatch_sends_and_records(fresh_db):
    when = f"{date.today() - timedelta(days=2)} 10:00:00"
    _add_completed_appointment(1, "919812345670", "Asha", when)

    result = dispatch_post_consultation_followups(days_ago=2)
    assert result["targeted"] == 1
    assert result["sent"] == 1

    conn = get_sqlite_connection()
    row = conn.execute("SELECT status FROM post_consultations").fetchone()
    conn.close()
    assert row["status"] == "sent"


def test_high_score_routes_to_google_review(fresh_db):
    when = f"{date.today() - timedelta(days=2)} 10:00:00"
    _add_completed_appointment(1, "919812345670", "Asha", when)
    dispatch_post_consultation_followups(days_ago=2)

    reply = handle_feedback_response("919812345670", "5")
    assert reply is not None
    assert "review" in reply.lower()

    conn = get_sqlite_connection()
    row = conn.execute("SELECT feedback_score, status FROM post_consultations").fetchone()
    conn.close()
    assert row["feedback_score"] == 5
    assert row["status"] == "completed"


def test_low_score_escalates_to_staff(fresh_db):
    when = f"{date.today() - timedelta(days=2)} 10:00:00"
    _add_completed_appointment(1, "919812345670", "Asha", when)
    dispatch_post_consultation_followups(days_ago=2)

    reply = handle_feedback_response("919812345670", "2")
    assert reply is not None

    conn = get_sqlite_connection()
    n = conn.execute(
        "SELECT COUNT(*) FROM staff_escalations WHERE status='pending'"
    ).fetchone()[0]
    conn.close()
    assert n == 1


def test_non_score_text_is_ignored(fresh_db):
    assert handle_feedback_response("919812345670", "hello") is None


def test_trigger_followups_endpoint(client, admin_headers):
    resp = client.post("/api/doctor/trigger-followups", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
