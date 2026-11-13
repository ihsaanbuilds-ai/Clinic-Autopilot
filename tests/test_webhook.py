"""WhatsApp webhook accepts JSON and Twilio-style form payloads."""
from app.doctor_router import handle_receptionist_ai


def test_webhook_json_payload(client):
    resp = client.post(
        "/api/doctor/whatsapp-webhook",
        json={"phone": "919812345670", "name": "Asha", "message": "hello"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert isinstance(body["reply"], str) and body["reply"]


def test_webhook_form_payload(client):
    resp = client.post(
        "/api/doctor/whatsapp-webhook",
        data={"From": "whatsapp:+919812345670", "Body": "hi", "ProfileName": "Asha"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_webhook_ignores_missing_fields(client):
    resp = client.post("/api/doctor/whatsapp-webhook", json={"phone": "919812345670"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_receptionist_ai_is_non_empty(fresh_db):
    reply = handle_receptionist_ai("hello", "919812345670", "Asha")
    assert isinstance(reply, str) and reply.strip()
