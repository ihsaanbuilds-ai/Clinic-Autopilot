"""Shared test fixtures.

Environment is configured *before* any application module is imported so that
``app.database`` binds to a throwaway SQLite file and no real WhatsApp message is
ever sent during tests.
"""
import os
import tempfile

# --- Must be set before importing anything from `app` -------------------------
_TMPDIR = tempfile.mkdtemp(prefix="clinic-tests-")
DB_FILE = os.path.join(_TMPDIR, "clinic_test.db")

os.environ["CLINIC_DB_PATH"] = DB_FILE
os.environ["DATABASE_URL"] = f"sqlite:///{DB_FILE}"
os.environ["ADMIN_SECRET"] = "test-admin-secret"
os.environ["GEMINI_API_KEY"] = ""            # disable Gemini entirely
os.environ["WHATSAPP_BRIDGE_RETRIES"] = "0"  # never hit the network
os.environ["WEBHOOK_SHARED_SECRET"] = ""     # webhook open in tests
# ------------------------------------------------------------------------------

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ADMIN_SECRET = os.environ["ADMIN_SECRET"]


@pytest.fixture()
def fresh_db():
    """Recreate the schema in a clean temp database for each test."""
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    import init_db

    init_db.init_all()
    return DB_FILE


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Replace the bridge sender everywhere so tests never touch the network."""
    sent = []

    def fake_send(phone, body):
        sent.append((phone, body))
        return True

    import app.notifier
    import app.receptionist
    import app.reminders
    import app.followup_engine
    import app.doctor_router

    for module in (
        app.notifier,
        app.receptionist,
        app.reminders,
        app.followup_engine,
        app.doctor_router,
    ):
        if hasattr(module, "send_whatsapp_message"):
            monkeypatch.setattr(module, "send_whatsapp_message", fake_send)

    return sent


@pytest.fixture()
def client(fresh_db):
    from app.main import app

    # Plain (non-context) client => FastAPI lifespan (scheduler) does not run.
    return TestClient(app)


@pytest.fixture()
def admin_headers():
    return {"X-Admin-Secret": ADMIN_SECRET}
