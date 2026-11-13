"""Emergency triage (non-clinical) + staff escalation bookkeeping."""
import app.escalation_manager as esc
from app.database import get_sqlite_connection
from app.doctor_router import check_emergency_triage


def test_emergency_keywords_detected():
    assert check_emergency_triage("I have severe chest pain") is True
    assert check_emergency_triage("doctor I cannot breathe") is True
    assert check_emergency_triage("I want to book an appointment") is False


def test_emergency_escalation_logs_pending_and_advises_112(fresh_db):
    reply = esc.trigger_emergency_escalation("919812345670", "Asha", "chest pain")
    assert "112" in reply or "108" in reply

    pending = esc.get_pending_escalations()
    assert len(pending) == 1
    assert pending[0]["reason"].startswith("EMERGENCY:")
    assert esc.is_patient_escalated("919812345670") is True


def test_escalation_is_refreshed_not_duplicated(fresh_db):
    esc.log_escalation("919812345670", "Asha", "first reason")
    esc.log_escalation("919812345670", "Asha", "second reason")
    conn = get_sqlite_connection()
    n = conn.execute("SELECT COUNT(*) FROM staff_escalations").fetchone()[0]
    conn.close()
    assert n == 1


def test_resolve_escalation_sets_status_and_timestamp(fresh_db):
    esc.log_escalation("919812345670", "Asha", "needs staff")
    assert esc.resolve_escalation("919812345670") is True

    conn = get_sqlite_connection()
    row = conn.execute(
        "SELECT status, resolved_at FROM staff_escalations ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert row["status"] == "resolved"
    assert row["resolved_at"] is not None
    assert esc.get_pending_escalations() == []


def test_emergency_message_never_diagnoses(fresh_db):
    reply = esc.trigger_emergency_escalation("919812345670", "Asha", "seizure")
    lowered = reply.lower()
    # No clinical advice — only emergency routing.
    for banned in ("take ", "tablet", "medicine", "mg", "diagnos"):
        assert banned not in lowered
