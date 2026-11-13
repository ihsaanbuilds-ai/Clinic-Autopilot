import pytest
from fastapi.testclient import TestClient
from app.main import app as main_app
from app.database import get_sqlite_connection
import init_db
import migrate_mumbai_v2
from app.escalation_manager import log_escalation
from app.license_manager import renew_subscription

client = TestClient(main_app)

@pytest.fixture(autouse=True)
def setup_test_db():
    init_db.init_all()
    migrate_mumbai_v2.run()

def test_webhook_fail_closed_auth(monkeypatch):
    monkeypatch.setattr("app.doctor_router.WEBHOOK_SHARED_SECRET", "super_secret_test_key_123")
    
    res = client.post("/api/doctor/whatsapp-webhook", json={"phone": "919999999999", "message": "hello"})
    assert res.status_code == 401

    res = client.post("/api/doctor/whatsapp-webhook", headers={"X-Webhook-Secret": "wrong_key"}, json={"phone": "919999999999", "message": "hello"})
    assert res.status_code == 401

    res = client.post("/api/doctor/whatsapp-webhook", headers={"X-Webhook-Secret": "super_secret_test_key_123"}, json={"phone": "919999999999", "message": "hello"})
    assert res.status_code == 200

def test_utr_replay_rejection(admin_headers):
    utr_test = "TEST_UTR_UNIQUE_9999"
    
    # First submission -> 200 OK
    res1 = client.post(
        "/api/subscription/submit-payment",
        data={"clinic_slug": "citycare-clinic", "utr_number": utr_test},
        headers=admin_headers,
    )
    assert res1.status_code in (200, 302, 303)

    # Replay identical UTR -> 409 Conflict
    res2 = client.post(
        "/api/subscription/submit-payment",
        data={"clinic_slug": "citycare-clinic", "utr_number": utr_test},
        headers=admin_headers,
    )
    assert res2.status_code == 409

def test_schedule_seeder_idempotency():
    init_db.init_all()
    init_db.init_all()
    migrate_mumbai_v2.run()
    
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM doctor_schedules")
    count = c.fetchone()[0]
    conn.close()
    assert count == 12

def test_repeat_escalation_upsert():
    phone = "919876543210"
    id1 = log_escalation(phone, "Test Patient", "Issue 1")
    assert id1 > 0
    
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute("UPDATE staff_escalations SET status = 'resolved' WHERE id = ?", (id1,))
    conn.commit()
    conn.close()

    id2 = log_escalation(phone, "Test Patient", "Issue 2")
    assert id2 > 0

def test_license_renewal_creates_missing_slug():
    result = renew_subscription(days=30, clinic_slug="new-unregistered-clinic")
    assert result["status"] == "success"
    
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute("SELECT active FROM clinic_license WHERE clinic_slug = ?", ("new-unregistered-clinic",))
    row = c.fetchone()
    conn.close()
    assert row is not None
    assert row[0] == 1
