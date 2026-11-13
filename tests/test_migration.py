"""Schema migration + dashboard read models."""
from app.database import get_sqlite_connection


def test_migration_is_idempotent(fresh_db):
    import migrate_mumbai_v2

    migrate_mumbai_v2.run()
    migrate_mumbai_v2.run()  # second run must not raise

    conn = get_sqlite_connection()
    idx = {r["name"]: r for r in conn.execute("PRAGMA index_list(appointments)")}
    conn.close()
    assert "ux_appointments_doctor_slot" in idx
    assert idx["ux_appointments_doctor_slot"]["partial"] == 1


def test_dashboard_metrics(client, admin_headers):
    resp = client.get("/api/dashboard/metrics?target_date=2030-01-01", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    counts = data.get("summary", data)
    # structure check
    assert isinstance(counts, dict)


def test_dashboard_doctors(client, admin_headers):
    resp = client.get("/api/dashboard/doctors", headers=admin_headers)
    assert resp.status_code == 200
    doctors = resp.json()
    doctors_list = doctors.get("doctors", doctors)  # accept either shape
    assert len(doctors_list) == 2
    assert {d["id"] for d in doctors_list} == {1, 2}


def test_branding_is_config_driven():
    from app import config

    assert config.CLINIC_SLUG == "citycare-clinic"
    assert "Mumbai" in config.CLINIC_ADDRESS or "Bandra" in config.CLINIC_ADDRESS
    assert config.EMERGENCY_NUMBERS
