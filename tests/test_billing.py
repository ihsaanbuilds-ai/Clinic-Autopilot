"""SaaS subscription status + manual UPI-UTR renewal (admin-only)."""
from datetime import datetime


def test_status_requires_admin(client):
    assert client.get("/api/subscription/status").status_code == 401


def test_status_returns_days_remaining(client, admin_headers):
    resp = client.get("/api/subscription/status", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["clinic_slug"] == "citycare-clinic"
    assert data["active"] is True
    assert data["days_remaining"] >= 29
    assert data["upi_intent"].startswith("upi://pay")


def test_renewal_extends_licence(client, admin_headers):
    before = client.get("/api/subscription/status", headers=admin_headers).json()["days_remaining"]
    resp = client.post(
        "/api/subscription/submit-payment",
        data={"clinic_slug": "citycare-clinic", "utr_number": "123456789012"},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    after = client.get("/api/subscription/status", headers=admin_headers).json()["days_remaining"]
    assert after >= before + 29


def test_renewal_rejects_short_utr(client, admin_headers):
    resp = client.post(
        "/api/subscription/submit-payment",
        data={"clinic_slug": "citycare-clinic", "utr_number": "123"},
        headers=admin_headers,
    )
    assert resp.status_code == 400


def test_renewal_requires_admin(client):
    resp = client.post(
        "/api/subscription/submit-payment",
        data={"clinic_slug": "citycare-clinic", "utr_number": "123456789012"},
    )
    assert resp.status_code == 401
