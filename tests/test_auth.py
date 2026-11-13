"""Admin authentication must fail closed on every operator endpoint."""
import app.auth


def test_dashboard_requires_secret(client):
    assert client.get("/api/dashboard/metrics").status_code == 401


def test_dashboard_rejects_wrong_secret(client):
    resp = client.get("/api/dashboard/metrics", headers={"X-Admin-Secret": "nope"})
    assert resp.status_code == 401


def test_dashboard_accepts_correct_secret(client, admin_headers):
    resp = client.get("/api/dashboard/metrics", headers=admin_headers)
    assert resp.status_code == 200


def test_dashboard_accepts_query_token(client):
    resp = client.get(f"/api/dashboard/metrics?admin_token={app.auth.ADMIN_SECRET}")
    assert resp.status_code == 200


def test_billing_requires_secret(client):
    assert client.get("/api/subscription/status").status_code == 401
    assert client.get("/api/subscription/status", headers={"X-Admin-Secret": "x"}).status_code == 401


def test_appointment_status_requires_secret(client):
    resp = client.post("/api/appointments/1/status", json={"status": "completed"})
    assert resp.status_code == 401


def test_trigger_followups_requires_secret(client):
    assert client.post("/api/doctor/trigger-followups").status_code == 401


def test_fails_closed_when_unconfigured(client, monkeypatch, admin_headers):
    monkeypatch.setattr(app.auth, "ADMIN_SECRET", "")
    resp = client.get("/api/dashboard/metrics", headers=admin_headers)
    assert resp.status_code == 503
