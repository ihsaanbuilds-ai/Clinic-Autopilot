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
EOF

cat << 'EOF' > app/billing_router.py
"""SaaS subscription billing for the clinic operator.

Admin-authenticated. Renewal is a manual UPI-UTR verification flow suitable for
a pilot (no payment-gateway dependency required to start earning).
"""
import os
import sqlite3
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Form, Depends

from app import config
from app.auth import verify_admin
from app.database import get_sqlite_connection

billing_router = APIRouter(
    prefix="/api/subscription",
    tags=["SaaS Billing"],
    dependencies=[Depends(verify_admin)],
)

SAAS_UPI_ID = os.getenv("SAAS_UPI_ID", "ihsaan@upi")
SAAS_UPI_NAME = os.getenv("SAAS_UPI_NAME", "ReceptionistAI SaaS")
SAAS_MONTHLY_FEE = int(os.getenv("SAAS_MONTHLY_FEE", "4999"))


@billing_router.get("/status")
def get_subscription_status(clinic_slug: str = None):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute(
        "SELECT plan_name, price_inr, active, valid_until FROM clinic_license WHERE clinic_slug = ?",
        (clinic_slug,),
    )
    row = c.fetchone()
    conn.close()

    if not row:
        return {"status": "inactive", "days_remaining": 0, "clinic_slug": clinic_slug}

    valid_until = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
    days_remaining = max(0, (valid_until - datetime.now()).days)

    upi_intent = (
        f"upi://pay?pa={SAAS_UPI_ID}"
        f"&pn={SAAS_UPI_NAME.replace(' ', '%20')}"
        f"&am={row['price_inr']}"
        f"&cu=INR"
        f"&tn=Subscription%20Renewal%20{clinic_slug}"
    )

    return {
        "clinic_slug": clinic_slug,
        "plan_name": row["plan_name"],
        "price_inr": row["price_inr"],
        "active": bool(row["active"] and days_remaining > 0),
        "valid_until": row["valid_until"],
        "days_remaining": days_remaining,
        "upi_intent": upi_intent,
        "upi_id": SAAS_UPI_ID,
    }


@billing_router.post("/submit-payment")
def submit_renewal_utr(clinic_slug: str = Form(None), utr_number: str = Form(...)):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    utr_clean = utr_number.strip()
    if len(utr_clean) < 8:
        raise HTTPException(status_code=400, detail="Please enter a valid UPI UTR/Transaction ID.")

    conn = get_sqlite_connection()
    c = conn.cursor()

    try:
        # Enforce uniqueness per UTR to prevent replay attacks before modifying license
        c.execute("""
            CREATE TABLE IF NOT EXISTS payment_utrs (
                utr_number TEXT PRIMARY KEY,
                submitted_at TIMESTAMP
            );
        """)
        
        existing = c.execute("SELECT utr_number FROM payment_utrs WHERE utr_number = ?", (utr_clean,)).fetchone()
        if existing:
            conn.close()
            raise HTTPException(status_code=409, detail="This UTR has already been recorded.")

        c.execute("SELECT valid_until FROM clinic_license WHERE clinic_slug = ?", (clinic_slug,))
        row = c.fetchone()

        current_expiry = datetime.now()
        if row and row["valid_until"]:
            existing_date = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
            if existing_date > current_expiry:
                current_expiry = existing_date

        new_expiry = (current_expiry + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")

        c.execute(
            "UPDATE clinic_license SET valid_until = ?, active = 1 WHERE clinic_slug = ?",
            (new_expiry, clinic_slug),
        )
        if c.rowcount == 0:
            c.execute(
                "INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until) "
                "VALUES (?, 'Monthly Pro', ?, 1, ?)",
                (clinic_slug, SAAS_MONTHLY_FEE, new_expiry),
            )

        c.execute("INSERT INTO payment_utrs (utr_number, submitted_at) VALUES (?, datetime('now'))", (utr_clean,))
        c.execute(
            """
            INSERT INTO payments (patient_phone, amount, razorpay_order_id, status)
            VALUES (?, ?, ?, 'verified')
            """,
            (f"UTR:{utr_clean}", SAAS_MONTHLY_FEE, f"SUB_{clinic_slug}_{int(datetime.now().timestamp())}"),
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {"status": "success", "message": "Subscription extended by 30 days!", "valid_until": new_expiry}
EOF

cat << 'EOF' > tests/test_audit_fixes.py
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
EOF

venv/bin/pytest tests/ -v
cat << 'EOF' > app/billing_router.py
"""SaaS subscription billing for the clinic operator.

Admin-authenticated. Renewal is a manual UPI-UTR verification flow suitable for
a pilot (no payment-gateway dependency required to start earning).
"""
import os
import sqlite3
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Form, Depends

from app import config
from app.auth import verify_admin
from app.database import get_sqlite_connection

billing_router = APIRouter(
    prefix="/api/subscription",
    tags=["SaaS Billing"],
    dependencies=[Depends(verify_admin)],
)

SAAS_UPI_ID = os.getenv("SAAS_UPI_ID", "ihsaan@upi")
SAAS_UPI_NAME = os.getenv("SAAS_UPI_NAME", "ReceptionistAI SaaS")
SAAS_MONTHLY_FEE = int(os.getenv("SAAS_MONTHLY_FEE", "4999"))


@billing_router.get("/status")
def get_subscription_status(clinic_slug: str = None):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute(
        "SELECT plan_name, price_inr, active, valid_until FROM clinic_license WHERE clinic_slug = ?",
        (clinic_slug,),
    )
    row = c.fetchone()
    conn.close()

    if not row:
        return {"status": "inactive", "days_remaining": 0, "clinic_slug": clinic_slug}

    valid_until = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
    days_remaining = max(0, (valid_until - datetime.now()).days)

    upi_intent = (
        f"upi://pay?pa={SAAS_UPI_ID}"
        f"&pn={SAAS_UPI_NAME.replace(' ', '%20')}"
        f"&am={row['price_inr']}"
        f"&cu=INR"
        f"&tn=Subscription%20Renewal%20{clinic_slug}"
    )

    return {
        "clinic_slug": clinic_slug,
        "plan_name": row["plan_name"],
        "price_inr": row["price_inr"],
        "active": bool(row["active"] and days_remaining > 0),
        "valid_until": row["valid_until"],
        "days_remaining": days_remaining,
        "upi_intent": upi_intent,
        "upi_id": SAAS_UPI_ID,
    }


@billing_router.post("/submit-payment")
def submit_renewal_utr(clinic_slug: str = Form(None), utr_number: str = Form(...)):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    utr_clean = utr_number.strip()
    if len(utr_clean) < 8:
        raise HTTPException(status_code=400, detail="Please enter a valid UPI UTR/Transaction ID.")

    conn = get_sqlite_connection()
    c = conn.cursor()

    try:
        # Enforce uniqueness per UTR to prevent replay attacks before modifying license
        c.execute("""
            CREATE TABLE IF NOT EXISTS payment_utrs (
                utr_number TEXT PRIMARY KEY,
                submitted_at TIMESTAMP
            );
        """)
        
        existing = c.execute("SELECT utr_number FROM payment_utrs WHERE utr_number = ?", (utr_clean,)).fetchone()
        if existing:
            conn.close()
            raise HTTPException(status_code=409, detail="This UTR has already been recorded.")

        c.execute("SELECT valid_until FROM clinic_license WHERE clinic_slug = ?", (clinic_slug,))
        row = c.fetchone()

        current_expiry = datetime.now()
        if row and row["valid_until"]:
            existing_date = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
            if existing_date > current_expiry:
                current_expiry = existing_date

        new_expiry = (current_expiry + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")

        c.execute(
            "UPDATE clinic_license SET valid_until = ?, active = 1 WHERE clinic_slug = ?",
            (new_expiry, clinic_slug),
        )
        if c.rowcount == 0:
            c.execute(
                "INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until) "
                "VALUES (?, 'Monthly Pro', ?, 1, ?)",
                (clinic_slug, SAAS_MONTHLY_FEE, new_expiry),
            )

        c.execute("INSERT INTO payment_utrs (utr_number, submitted_at) VALUES (?, datetime('now'))", (utr_clean,))
        c.execute(
            """
            INSERT INTO payments (patient_phone, amount, razorpay_order_id, status)
            VALUES (?, ?, ?, 'verified')
            """,
            (f"UTR:{utr_clean}", SAAS_MONTHLY_FEE, f"SUB_{clinic_slug}_{int(datetime.now().timestamp())}"),
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {"status": "success", "message": "Subscription extended by 30 days!", "valid_until": new_expiry}
EOF

cat << 'EOF' > tests/test_audit_fixes.py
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
EOF

venv/bin/pytest tests/ -v
# Check status
git status
# Create a local backup branch before scrubbing
git branch backup-pre-scrub
grep -q "auth_info_baileys" .gitignore || echo -e "\n# Baileys auth tokens\nwhatsapp-bridge/auth_info_baileys/\nauth_info_baileys/" >> .gitignore
git add .gitignore
git commit -m "chore: ensure baileys session directory is gitignored" || true
# Install git-filter-repo if not present
pip install git-filter-repo || sudo apt-get install git-filter-repo -y
# Scrub auth_info_baileys completely from every commit in repository history
git filter-repo --path whatsapp-bridge/auth_info_baileys --invert-paths --force
# Fallback alternative if git-filter-repo is not installed
git filter-branch --force --index-filter   'git rm -rf --cached --ignore-unmatch whatsapp-bridge/auth_info_baileys'   --prune-empty --tag-name-filter cat -- --all
git log --all --full-history -- "whatsapp-bridge/auth_info_baileys/*"
git reflog expire --expire=now --all
git gc --prune=now --aggressive
venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
with open("app/main.py", "r") as f:
    code = f.read()
print("Includes billing_router?", "billing_router" in code)
for line in code.splitlines():
    if "include_router" in line:
        print(line)
PYEOF

python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    code = f.read()

# 1. Ensure doctor_schedules table exists in migration
schedules_sql = """
    c.execute('''
        CREATE TABLE IF NOT EXISTS doctor_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            slot_duration_minutes INTEGER DEFAULT 30,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id),
            UNIQUE(doctor_id, day_of_week, start_time)
        )
    ''')
"""

# 2. Ensure partial index replaces the old rigid unique constraint on appointments
index_sql = """
    # Recreate appointments table without table-level UNIQUE if needed, and add partial index
    c.execute("DROP INDEX IF EXISTS ux_appointments_doctor_slot")
    c.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
        ON appointments(doctor_id, appointment_time)
        WHERE status IN ('confirmed', 'completed', 'arrived')
    ''')
"""

# Replace or append to run()
if "ux_appointments_doctor_slot" not in code:
    code = code.replace("def run():", "def run():\n" + schedules_sql + "\n" + index_sql)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Restored schema and partial unique index to migrate_mumbai_v2.py")
else:
    print("ℹ️ Migration already contains index logic.")
PYEOF

grep -rn "UNIQUE(doctor_id, appointment_time)" app/ init_db.py migrate_mumbai_v2.py
python3 - << 'PYEOF'
path = "init_db.py"
with open(path, "r") as f:
    code = f.read()

# 1. Remove table-level UNIQUE from appointments definition
code = code.replace("UNIQUE(doctor_id, appointment_time)", "-- partial index below")

# 2. Ensure partial index is created
if "ux_appointments_doctor_slot" not in code:
    idx_sql = """
    c.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
        ON appointments(doctor_id, appointment_time)
        WHERE status IN ('confirmed', 'completed', 'arrived')
    ''')
"""
    code = code.replace("conn.commit()", idx_sql + "\n    conn.commit()")

# 3. Add doctor_schedules table creation
sched_sql = """
    c.execute('''
        CREATE TABLE IF NOT EXISTS doctor_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            slot_duration_minutes INTEGER DEFAULT 30,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id),
            UNIQUE(doctor_id, day_of_week, start_time)
        )
    ''')
"""
if "doctor_schedules" not in code:
    code = code.replace("CREATE TABLE IF NOT EXISTS appointments", sched_sql + "\n    c.execute('''CREATE TABLE IF NOT EXISTS appointments")

with open(path, "w") as f:
    f.write(code)
print("✅ Fixed init_db.py")
PYEOF

python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    code = f.read()

code = code.replace("UNIQUE(doctor_id, appointment_time)", "-- partial index below")

with open(path, "w") as f:
    f.write(code)
print("✅ Cleaned migrate_mumbai_v2.py")
PYEOF

python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    code = f.read()

target = """    c.execute(
        "UPDATE clinic_license SET valid_until = ?, active = 1 WHERE clinic_slug = ?",
        (new_expiry, clinic_slug),
    )"""

replacement = """    c.execute(
        "UPDATE clinic_license SET valid_until = ?, active = 1 WHERE clinic_slug = ?",
        (new_expiry, clinic_slug),
    )
    if c.rowcount == 0:
        c.execute(
            "INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until) "
            "VALUES (?, 'Monthly Pro', 4999, 1, ?)",
            (clinic_slug, new_expiry),
        )"""

if target in code and "if c.rowcount == 0:" not in code:
    code = code.replace(target, replacement)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Fixed license_manager.py")
else:
    print("ℹ️ license_manager.py already up to date or target not matched")
PYEOF

python3 - << 'PYEOF'
from app.main import app
routes = [r.path for r in app.routes if hasattr(r, "path") and "subscription" in r.path]
print("Subscription routes on app:", routes)
PYEOF

python3 - << 'PYEOF'
from app.billing_router import billing_router
print("billing_router routes:", [r.path for r in billing_router.routes])
print("billing_router prefix:", billing_router.prefix)
PYEOF

python3 - << 'PYEOF'
with open("app/license_manager.py") as f:
    lines = f.readlines()
for i, l in enumerate(lines):
    if "def renew_subscription" in l:
        print("".join(lines[i:i+30]))
        break
PYEOF

cat << 'EOF' > app/billing_router.py
"""SaaS subscription billing for the clinic operator.

Admin-authenticated. Renewal is a manual UPI-UTR verification flow suitable for
a pilot (no payment-gateway dependency required to start earning).
"""
import os
import sqlite3
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Form, Depends

from app import config
from app.auth import verify_admin
from app.database import get_sqlite_connection

billing_router = APIRouter(
    prefix="/api/subscription",
    tags=["SaaS Billing"],
    dependencies=[Depends(verify_admin)],
)

SAAS_UPI_ID = os.getenv("SAAS_UPI_ID", "ihsaan@upi")
SAAS_UPI_NAME = os.getenv("SAAS_UPI_NAME", "ReceptionistAI SaaS")
SAAS_MONTHLY_FEE = int(os.getenv("SAAS_MONTHLY_FEE", "4999"))


@billing_router.get("/status")
def get_subscription_status(clinic_slug: str = None):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    conn = get_sqlite_connection()
    c = conn.cursor()
    c.execute(
        "SELECT plan_name, price_inr, active, valid_until FROM clinic_license WHERE clinic_slug = ?",
        (clinic_slug,),
    )
    row = c.fetchone()
    conn.close()

    if not row:
        return {"status": "inactive", "days_remaining": 0, "clinic_slug": clinic_slug}

    valid_until = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
    days_remaining = max(0, (valid_until - datetime.now()).days)

    upi_intent = (
        f"upi://pay?pa={SAAS_UPI_ID}"
        f"&pn={SAAS_UPI_NAME.replace(' ', '%20')}"
        f"&am={row['price_inr']}"
        f"&cu=INR"
        f"&tn=Subscription%20Renewal%20{clinic_slug}"
    )

    return {
        "clinic_slug": clinic_slug,
        "plan_name": row["plan_name"],
        "price_inr": row["price_inr"],
        "active": bool(row["active"] and days_remaining > 0),
        "valid_until": row["valid_until"],
        "days_remaining": days_remaining,
        "upi_intent": upi_intent,
        "upi_id": SAAS_UPI_ID,
    }


@billing_router.post("/submit-payment")
def submit_renewal_utr(clinic_slug: str = Form(None), utr_number: str = Form(...)):
    clinic_slug = clinic_slug or config.CLINIC_SLUG
    utr_clean = utr_number.strip()
    if len(utr_clean) < 8:
        raise HTTPException(status_code=400, detail="Please enter a valid UPI UTR/Transaction ID.")

    conn = get_sqlite_connection()
    c = conn.cursor()

    try:
        # Enforce uniqueness per UTR to prevent replay attacks BEFORE modifying license
        c.execute("""
            CREATE TABLE IF NOT EXISTS payment_utrs (
                utr_number TEXT PRIMARY KEY,
                submitted_at TIMESTAMP
            );
        """)
        
        existing = c.execute("SELECT utr_number FROM payment_utrs WHERE utr_number = ?", (utr_clean,)).fetchone()
        if existing:
            conn.close()
            raise HTTPException(status_code=409, detail="This UTR has already been recorded.")

        c.execute("SELECT valid_until FROM clinic_license WHERE clinic_slug = ?", (clinic_slug,))
        row = c.fetchone()

        current_expiry = datetime.now()
        if row and row["valid_until"]:
            existing_date = datetime.strptime(row["valid_until"], "%Y-%m-%d %H:%M:%S")
            if existing_date > current_expiry:
                current_expiry = existing_date

        new_expiry = (current_expiry + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")

        c.execute(
            "UPDATE clinic_license SET valid_until = ?, active = 1 WHERE clinic_slug = ?",
            (new_expiry, clinic_slug),
        )
        if c.rowcount == 0:
            c.execute(
                "INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until) "
                "VALUES (?, 'Monthly Pro', ?, 1, ?)",
                (clinic_slug, SAAS_MONTHLY_FEE, new_expiry),
            )

        c.execute("INSERT INTO payment_utrs (utr_number, submitted_at) VALUES (?, datetime('now'))", (utr_clean,))
        c.execute(
            """
            INSERT INTO payments (patient_phone, amount, razorpay_order_id, status)
            VALUES (?, ?, ?, 'verified')
            """,
            (f"UTR:{utr_clean}", SAAS_MONTHLY_FEE, f"SUB_{clinic_slug}_{int(datetime.now().timestamp())}"),
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {"status": "success", "message": "Subscription extended by 30 days!", "valid_until": new_expiry}
EOF

python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    code = f.read()

target = """    c.execute(\"\"\"
        UPDATE clinic_license 
        SET active = 1, valid_until = ? 
        WHERE clinic_slug = ?
    \"\"\", (new_expiry_str, clinic_slug))"""

replacement = """    c.execute(\"\"\"
        UPDATE clinic_license 
        SET active = 1, valid_until = ? 
        WHERE clinic_slug = ?
    \"\"\", (new_expiry_str, clinic_slug))
    if c.rowcount == 0:
        c.execute(\"\"\"
            INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until)
            VALUES (?, 'Monthly Pro', 4999, 1, ?)
        \"\"\", (clinic_slug, new_expiry_str))"""

code = code.replace(target, replacement)
with open(path, "w") as f:
    f.write(code)
print("✅ Updated app/license_manager.py")
PYEOF

venv/bin/pytest tests/ -v
cat init_db.py
cat << 'EOF' > init_db.py
import sqlite3
import os
from app.config import DB_PATH

def init_all():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 1. Clinics (tenant)
    c.execute("""
        CREATE TABLE IF NOT EXISTS clinics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone_number_id TEXT
        )
    """)

    # 2. Doctors
    c.execute("""
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            phone TEXT UNIQUE,
            consultation_fee INTEGER DEFAULT 500,
            active INTEGER DEFAULT 1
        )
    """)

    # 3. Doctor Schedules
    c.execute("""
        CREATE TABLE IF NOT EXISTS doctor_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            slot_duration_minutes INTEGER DEFAULT 30,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id),
            UNIQUE(doctor_id, day_of_week, start_time)
        )
    """)

    # 4. Appointments (no table-level unique; enforced via partial index)
    c.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            doctor_name TEXT,
            appointment_time TIMESTAMP NOT NULL,
            status TEXT DEFAULT 'confirmed',
            reminder_24h_sent INTEGER DEFAULT 0,
            reminder_2h_sent INTEGER DEFAULT 0,
            opt_out INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            doctor_id INTEGER DEFAULT 1
        )
    """)

    # Partial unique index to allow cancelled appointments without collision
    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
        ON appointments(doctor_id, appointment_time)
        WHERE status IN ('confirmed', 'completed', 'arrived')
    """)

    # 5. Clinic License
    c.execute("""
        CREATE TABLE IF NOT EXISTS clinic_license (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_slug TEXT UNIQUE,
            plan_name TEXT,
            price_inr INTEGER,
            active INTEGER DEFAULT 1,
            valid_until TIMESTAMP
        )
    """)

    # 6. Escalations
    c.execute("""
        CREATE TABLE IF NOT EXISTS staff_escalations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            reason TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP,
            UNIQUE(patient_phone)
        )
    """)

    # 7. Followups & Reviews
    c.execute("""
        CREATE TABLE IF NOT EXISTS followups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            appointment_id INTEGER,
            score INTEGER,
            feedback TEXT,
            status TEXT DEFAULT 'sent',
            sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 8. Payments
    c.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_phone TEXT,
            amount INTEGER,
            razorpay_order_id TEXT,
            status TEXT DEFAULT 'created',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS payment_utrs (
            utr_number TEXT PRIMARY KEY,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()
    print("✅ Canonical schema applied successfully.")

if __name__ == "__main__":
    init_all()
EOF

venv/bin/pytest tests/ -v
cat << 'EOF' > init_db.py
"""Canonical schema for a fresh Clinic Autopilot install.

Keep this in sync with `migrate_mumbai_v2.py`; the two must produce an identical
schema for a fresh database and an upgraded one.
"""
import sqlite3
import os
from datetime import datetime, timedelta

DB_PATH = os.getenv("CLINIC_DB_PATH") or os.path.join(
    os.path.dirname(__file__), "clinic.db"
)


def init_all():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 1. Clinics (tenant) — one row per onboarded clinic.
    c.execute("""
        CREATE TABLE IF NOT EXISTS clinics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone_number_id TEXT
        )
    """)

    # 2. Doctors.
    c.execute("""
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            phone TEXT UNIQUE,
            consultation_fee INTEGER DEFAULT 500,
            active INTEGER DEFAULT 1
        )
    """)

    # 3. Doctor Schedules.
    c.execute("""
        CREATE TABLE IF NOT EXISTS doctor_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            slot_duration_minutes INTEGER DEFAULT 30,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id),
            UNIQUE(doctor_id, day_of_week, start_time)
        )
    """)

    # 4. Appointments — uniqueness enforced via partial unique index.
    c.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            doctor_name TEXT,
            appointment_time TIMESTAMP NOT NULL,
            status TEXT DEFAULT 'confirmed',
            reminder_24h_sent INTEGER DEFAULT 0,
            reminder_2h_sent INTEGER DEFAULT 0,
            opt_out INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            doctor_id INTEGER DEFAULT 1
        )
    """)

    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
        ON appointments(doctor_id, appointment_time)
        WHERE status IN ('confirmed', 'completed', 'arrived')
    """)

    # 5. Blocked dates — per doctor.
    c.execute("""
        CREATE TABLE IF NOT EXISTS blocked_dates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER DEFAULT 1,
            blocked_date DATE NOT NULL,
            reason TEXT DEFAULT 'Doctor on leave',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(doctor_id, blocked_date)
        )
    """)

    # 6. Waitlist.
    c.execute("""
        CREATE TABLE IF NOT EXISTS waitlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            preferred_date DATE NOT NULL,
            preferred_time TEXT,
            status TEXT DEFAULT 'waiting',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            doctor_id INTEGER DEFAULT 1
        )
    """)

    # 7. Patient conversation sessions.
    c.execute("""
        CREATE TABLE IF NOT EXISTS patient_sessions (
            phone TEXT PRIMARY KEY,
            last_date TEXT,
            pending_intent TEXT,
            doctor_id INTEGER DEFAULT 1,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 8. Staff escalations (human takeover + emergency log).
    c.execute("""
        CREATE TABLE IF NOT EXISTS staff_escalations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            reason TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP,
            UNIQUE(patient_phone)
        )
    """)

    # 9. Post-consultation follow-ups / review funnel.
    c.execute("""
        CREATE TABLE IF NOT EXISTS post_consultations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appointment_id INTEGER,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            consultation_date DATE,
            followup_sent_at TIMESTAMP,
            feedback_score INTEGER,
            review_link_sent INTEGER DEFAULT 0,
            status TEXT DEFAULT 'sent',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 10. Payments & UTR replay tracking.
    c.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appointment_id INTEGER,
            patient_phone TEXT,
            amount INTEGER,
            razorpay_order_id TEXT UNIQUE,
            razorpay_payment_id TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS payment_utrs (
            utr_number TEXT PRIMARY KEY,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 11. Clinic licence / subscription.
    c.execute("""
        CREATE TABLE IF NOT EXISTS clinic_license (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_slug TEXT UNIQUE,
            plan_name TEXT DEFAULT 'Monthly Pro',
            price_inr INTEGER DEFAULT 4999,
            active INTEGER DEFAULT 1,
            valid_until TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --- Seed data -------------------------------------------------------
    c.execute("""
        INSERT OR IGNORE INTO clinics (id, name, phone_number_id)
        VALUES (1, 'CityCare Multispeciality Clinic', NULL)
    """)

    c.execute("""
        INSERT OR IGNORE INTO doctors (id, name, specialty, phone, consultation_fee, active)
        VALUES
            (1, 'Dr. Rohan Mehta', 'General Medicine', '918928740867', 600, 1),
            (2, 'Dr. Priya Nair', 'Dental Surgeon', '919876543201', 800, 1)
    """)

    expiry = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
        INSERT OR IGNORE INTO clinic_license (id, clinic_slug, plan_name, price_inr, active, valid_until)
        VALUES (1, 'citycare-clinic', 'Monthly Pro', 4999, 1, ?)
    """, (expiry,))

    conn.commit()
    conn.close()
    print("✅ Canonical schema applied successfully.")


if __name__ == "__main__":
    init_all()
EOF

python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    code = f.read()

seeder_code = """
    # Seed 12 standard shifts (2 doctors x Mon-Sat)
    for doc_id in (1, 2):
        for day in range(6):  # Mon-Sat
            c.execute('''
                INSERT OR IGNORE INTO doctor_schedules (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_active)
                VALUES (?, ?, '09:00', '17:00', 30, 1)
            ''', (doc_id, day))
"""

if "Seed 12 standard shifts" not in code:
    code = code.replace("conn.commit()", seeder_code + "\n    conn.commit()", 1)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Injected schedule seeds into migrate_mumbai_v2.py")
else:
    print("ℹ️ Schedules already seeded in migrate_mumbai_v2.py")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
with open("migrate_mumbai_v2.py") as f:
    lines = f.readlines()
start = max(0, 190)
end = min(len(lines), 225)
for i in range(start, end):
    print(f"{i+1:3d}: {lines[i]}", end="")
PYEOF

python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    code = f.read()

bad_block = """     # Seed 12 standard shifts (2 doctors x Mon-Sat)
     for doc_id in (1, 2):
         for day in range(6):  # Mon-Sat
             c.execute('''
                 INSERT OR IGNORE INTO doctor_schedules (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_active)
                 VALUES (?, ?, '09:00', '17:00', 30, 1)
             ''', (doc_id, day))

     conn.commit()"""

good_block = """        # Seed 12 standard shifts (2 doctors x Mon-Sat)
        for doc_id in (1, 2):
            for day in range(6):  # Mon-Sat
                c.execute('''
                    INSERT OR IGNORE INTO doctor_schedules (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_active)
                    VALUES (?, ?, '09:00', '17:00', 30, 1)
                ''', (doc_id, day))

        conn.commit()"""

if bad_block in code:
    code = code.replace(bad_block, good_block)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Fixed indentation in migrate_mumbai_v2.py")
else:
    # Alternative robust line replacement
    lines = code.splitlines(keepends=True)
    new_lines = []
    for line in lines:
        if line.startswith("     # Seed 12") or line.startswith("     for ") or line.startswith("         for ") or line.startswith("             c.execute") or line.startswith("                 INSERT") or line.startswith("                 VALUES") or line.startswith("             ''', (doc_id") or line.startswith("     conn.commit()"):
            new_lines.append("   " + line)
        else:
            new_lines.append(line)
    with open(path, "w") as f:
        f.writelines(new_lines)
    print("✅ Indentation patched line-by-line.")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    # Match the unindented schedule seed block lines and indent by 8 spaces
    if line.strip().startswith("# Seed 12 standard shifts") or \
       line.strip().startswith("for doc_id in (1, 2):") or \
       line.strip().startswith("for day in range(6):") or \
       line.strip().startswith("c.execute('''") or \
       "INSERT OR IGNORE INTO doctor_schedules" in line or \
       "VALUES (?, ?, '09:00', '17:00'" in line or \
       "''', (doc_id, day))" in line or \
       (line.strip() == "conn.commit()" and len(line) - len(line.lstrip()) < 8):
        new_lines.append("        " + line.strip() + "\n")
    else:
        new_lines.append(line)

with open(path, "w") as f:
    f.writelines(new_lines)

print("✅ Successfully re-indented migrate_mumbai_v2.py")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    if "DROP INDEX IF EXISTS ux_appointments_doctor_slot" in line or \
       "CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot" in line or \
       "ON appointments(doctor_id, appointment_time)" in line or \
       "WHERE status IN ('confirmed', 'completed', 'arrived')" in line or \
       (line.strip() == "''')" and len(line) - len(line.lstrip()) < 8):
        
        # Force exactly 8 spaces of indentation
        if line.strip() != "":
            new_lines.append("        " + line.lstrip())
        else:
            new_lines.append(line)
    else:
        new_lines.append(line)

with open(path, "w") as f:
    f.writelines(new_lines)

print("✅ Fixed indentation in migrate_mumbai_v2.py!")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
import sys

path = "migrate_mumbai_v2.py"
with open(path, "r") as f:
    content = f.read()

# Keep everything before the run() function (imports, helper functions)
pre_run = content.split("def run():")[0]

# Write a clean, perfectly indented run() function
fresh_run = """def run():
    import sqlite3
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    c = conn.cursor()
    try:
        c.execute("PRAGMA foreign_keys = OFF")
        
        c.execute('''
            CREATE TABLE IF NOT EXISTS doctor_schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doctor_id INTEGER NOT NULL,
                day_of_week INTEGER NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                slot_duration_minutes INTEGER DEFAULT 30,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (doctor_id) REFERENCES doctors(id),
                UNIQUE(doctor_id, day_of_week, start_time)
            )
        ''')

        c.execute("DROP INDEX IF EXISTS ux_appointments_doctor_slot")
        c.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
            ON appointments(doctor_id, appointment_time)
            WHERE status IN ('confirmed', 'completed', 'arrived')
        ''')

        if _appointments_has_global_unique_time(c):
            _rebuild_appointments(c)
        _add_column_if_missing(c, "appointments", "doctor_name", "TEXT")
        _rebuild_blocked_dates(c)
        _add_column_if_missing(c, "staff_escalations", "resolved_at", "TIMESTAMP")
        _add_column_if_missing(c, "staff_escalations", "created_at", "TIMESTAMP")
        _reconcile_post_consultations(c)
        _reconcile_patient_sessions(c)
        _seed_tenant(c)

        # Seed 12 standard shifts (2 doctors x Mon-Sat)
        for doc_id in (1, 2):
            for day in range(6):
                c.execute('''
                    INSERT OR IGNORE INTO doctor_schedules (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_active)
                    VALUES (?, ?, '09:00', '17:00', 30, 1)
                ''', (doc_id, day))

        conn.commit()
        print("✅ Migration v2 (Mumbai multi-doctor template) applied.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

if __name__ == "__main__":
    run()
"""

with open(path, "w") as f:
    f.write(pre_run + fresh_run)

print("✅ Reconstructed run() function in migrate_mumbai_v2.py")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "init_db.py"
with open(path, "r") as f:
    code = f.read()

# 1. Add timeout to prevent database locks
code = code.replace("conn = sqlite3.connect(DB_PATH)", "conn = sqlite3.connect(DB_PATH, timeout=10.0)")

# 2. Strip out the UNIQUE(patient_phone) line
lines = code.splitlines()
new_lines = []
for line in lines:
    if "UNIQUE(patient_phone)" in line:
        continue # Skip this line
    new_lines.append(line)

with open(path, "w") as f:
    f.write("\n".join(new_lines))

print("✅ Applied timeout and removed unique phone constraint in init_db.py")
PYEOF

venv/bin/pytest tests/ -v
cat << 'EOF' > init_db.py
"""Canonical schema for a fresh Clinic Autopilot install.

Keep this in sync with `migrate_mumbai_v2.py`; the two must produce an identical
schema for a fresh database and an upgraded one.
"""
import sqlite3
import os
from datetime import datetime, timedelta

DB_PATH = os.getenv("CLINIC_DB_PATH") or os.path.join(
    os.path.dirname(__file__), "clinic.db"
)

def init_all():
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS clinics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone_number_id TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            phone TEXT UNIQUE,
            consultation_fee INTEGER DEFAULT 500,
            active INTEGER DEFAULT 1
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS doctor_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            slot_duration_minutes INTEGER DEFAULT 30,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id),
            UNIQUE(doctor_id, day_of_week, start_time)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            doctor_name TEXT,
            appointment_time TIMESTAMP NOT NULL,
            status TEXT DEFAULT 'confirmed',
            reminder_24h_sent INTEGER DEFAULT 0,
            reminder_2h_sent INTEGER DEFAULT 0,
            opt_out INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            doctor_id INTEGER DEFAULT 1
        )
    """)

    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_appointments_doctor_slot
        ON appointments(doctor_id, appointment_time)
        WHERE status IN ('confirmed', 'completed', 'arrived')
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS blocked_dates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER DEFAULT 1,
            blocked_date DATE NOT NULL,
            reason TEXT DEFAULT 'Doctor on leave',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(doctor_id, blocked_date)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS waitlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            preferred_date DATE NOT NULL,
            preferred_time TEXT,
            status TEXT DEFAULT 'waiting',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            doctor_id INTEGER DEFAULT 1
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS patient_sessions (
            phone TEXT PRIMARY KEY,
            last_date TEXT,
            pending_intent TEXT,
            doctor_id INTEGER DEFAULT 1,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS staff_escalations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            reason TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS post_consultations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appointment_id INTEGER,
            patient_phone TEXT NOT NULL,
            patient_name TEXT,
            consultation_date DATE,
            followup_sent_at TIMESTAMP,
            feedback_score INTEGER,
            review_link_sent INTEGER DEFAULT 0,
            status TEXT DEFAULT 'sent',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appointment_id INTEGER,
            patient_phone TEXT,
            amount INTEGER,
            razorpay_order_id TEXT UNIQUE,
            razorpay_payment_id TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS payment_utrs (
            utr_number TEXT PRIMARY KEY,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS clinic_license (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_slug TEXT UNIQUE,
            plan_name TEXT DEFAULT 'Monthly Pro',
            price_inr INTEGER DEFAULT 4999,
            active INTEGER DEFAULT 1,
            valid_until TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        INSERT OR IGNORE INTO clinics (id, name, phone_number_id)
        VALUES (1, 'CityCare Multispeciality Clinic', NULL)
    """)

    c.execute("""
        INSERT OR IGNORE INTO doctors (id, name, specialty, phone, consultation_fee, active)
        VALUES
            (1, 'Dr. Rohan Mehta', 'General Medicine', '918928740867', 600, 1),
            (2, 'Dr. Priya Nair', 'Dental Surgeon', '919876543201', 800, 1)
    """)

    expiry = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
        INSERT OR IGNORE INTO clinic_license (id, clinic_slug, plan_name, price_inr, active, valid_until)
        VALUES (1, 'citycare-clinic', 'Monthly Pro', 4999, 1, ?)
    """, (expiry,))

    conn.commit()
    conn.close()
    print("✅ Canonical schema applied successfully.")

if __name__ == "__main__":
    init_all()
EOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    code = f.read()

replacement = """    if c.rowcount == 0:
        c.execute(\"\"\"
            INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until)
            VALUES (?, 'Monthly Pro', 4999, 1, ?)
        \"\"\", (clinic_slug, new_expiry_str))
    
    conn.commit()"""

if "INSERT INTO clinic_license" not in code:
    code = code.replace("    conn.commit()", replacement)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Fixed app/license_manager.py")
else:
    print("ℹ️ app/license_manager.py already patched")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    lines = f.readlines()

new_lines = []
patched = False

for line in lines:
    if "conn.commit()" in line and not patched:
        indent = line[:len(line) - len(line.lstrip())]
        new_lines.append(indent + "if c.rowcount == 0:\n")
        new_lines.append(indent + "    c.execute(\"INSERT INTO clinic_license (clinic_slug, plan_name, price_inr, active, valid_until) VALUES (?, 'Monthly Pro', 4999, 1, ?)\", (clinic_slug, new_expiry_str))\n")
        new_lines.append(line)
        patched = True
    else:
        new_lines.append(line)

with open(path, "w") as f:
    f.writelines(new_lines)

print("✅ Fixed app/license_manager.py perfectly")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
with open("app/license_manager.py") as f:
    print(f.read())
PYEOF

python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    code = f.read()

old_path_def = """DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "clinic.db")"""
new_path_def = """from app.config import DB_PATH"""

if old_path_def in code:
    code = code.replace(old_path_def, new_path_def)
    with open(path, "w") as f:
        f.write(code)
    print("✅ Fixed DB_PATH in app/license_manager.py to use config.DB_PATH")
else:
    print("ℹ️ DB_PATH already uses config or different structure")
PYEOF

venv/bin/pytest tests/ -v
python3 - << 'PYEOF'
path = "app/license_manager.py"
with open(path, "r") as f:
    code = f.read()

# Replace config import with robust local DB_PATH fallback
old_import = "from app.config import DB_PATH"
new_import = """try:
    from app.config import DB_PATH
except ImportError:
    DB_PATH = os.getenv("CLINIC_DB_PATH") or os.path.join(os.path.dirname(os.path.dirname(__file__)), "clinic.db")"""

if old_import in code:
    code = code.replace(old_import, new_import)
else:
    # Prepend DB_PATH definition at the top if not present
    code = """import os
import sqlite3
from datetime import datetime, timedelta

DB_PATH = os.getenv("CLINIC_DB_PATH") or os.path.join(os.path.dirname(os.path.dirname(__file__)), "clinic.db")\n""" + code

with open(path, "w") as f:
    f.write(code)

print("✅ Patched DB_PATH definition in app/license_manager.py")
PYEOF

venv/bin/pytest tests/ -v
opencode
node server.js
rm -rf auth_info_baileys
node server.js
venv/bin/uvicorn app.main:app --reload --port 8000
lsof -i :8000
fuser -k 8000/tcp
venv/bin/uvicorn app.main:app --reload --port 8000
kill -9 1392
fuser -k -9 8000/tcp
venv/bin/uvicorn app.main:app --reload --port 8000
venv/bin/uvicorn app.main:app --reload --port 8001
curl -I http://127.0.0.1:8001/docs
# 1. Unauthenticated request (should fail closed with 401 or 403)
curl -I http://127.0.0.1:8001/admin
# 2. Authenticated request using your ADMIN_SECRET from .env
# (replace 'your_admin_secret_here' with your actual secret)
curl -I -H "X-Admin-Secret: your_admin_secret_here" http://127.0.0.1:8001/admin
# 1. Without secret (must fail closed: 401 or 403)
curl -X POST http://127.0.0.1:8001/api/webhook   -H "Content-Type: application/json"   -d '{"message": "Hello"}'
# 2. With valid X-Webhook-Secret header
curl -X POST http://127.0.0.1:8001/api/webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: your_webhook_secret_here"   -d '{"phone": "919876543210", "message": "Hi, I want to book an appointment"}'
python3 - << 'PYEOF'
from app.main import app
for route in app.routes:
    methods = getattr(route, 'methods', None)
    print(f"{list(methods) if methods else 'ALL'} -> {route.path}")
PYEOF

cd /home/ihsaan/clinic-autopilot
python3 - << 'PYEOF'
from app.main import app
for route in app.routes:
    methods = getattr(route, 'methods', None)
    print(f"{list(methods) if methods else 'ALL'} -> {route.path}")
PYEOF

python3 - << 'PYEOF'
from app.main import app
from starlette.routing import Route, Mount

def list_routes(routes, prefix=""):
    for r in routes:
        if isinstance(r, Route):
            methods = list(r.methods or [])
            print(f"{methods} -> {prefix}{r.path}")
        elif isinstance(r, Mount):
            list_routes(r.routes, prefix=prefix + r.path)
        elif hasattr(r, "app") and hasattr(r.app, "routes"):
            list_routes(r.app.routes, prefix=prefix)
        elif hasattr(r, "routes"):
            list_routes(r.routes, prefix=prefix)

list_routes(app.routes)
PYEOF

cat app/main.py
ls -la app/
cat tests/test_webhook.py
sed -n '1,35p' tests/test_audit_fixes.py
python3 - << 'PYEOF'
from app.doctor_router import WEBHOOK_SHARED_SECRET
print("Configured Secret:", repr(WEBHOOK_SHARED_SECRET))
PYEOF

curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -d '{"phone": "919999999999", "message": "hello"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: <YOUR_SECRET>"   -d '{"phone": "919999999999", "name": "Asha", "message": "hello"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "hello"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "Help, patient has severe chest pain and breathing trouble"}'
python3 - << 'PYEOF'
from app.database import get_sqlite_connection
conn = get_sqlite_connection()
c = conn.cursor()
c.execute("SELECT id, patient_phone, reason, status FROM staff_escalations ORDER BY id DESC LIMIT 1")
print("Latest escalation:", c.fetchone())
conn.close()
PYEOF

curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "Book appointment tomorrow at 10:30 am"}'
python3 - << 'PYEOF'
import inspect
from app.doctor_router import handle_receptionist_ai
print(inspect.getsource(handle_receptionist_ai))
PYEOF

curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "resume bot"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "Book appointment tomorrow at 10:30 am"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "1"}'
python3 - << 'PYEOF'
from app.database import get_sqlite_connection
conn = get_sqlite_connection()
c = conn.cursor()
c.execute("""
    SELECT id, patient_name, patient_phone, appointment_time, doctor_id, status 
    FROM appointments 
    WHERE patient_phone = '919999999999' 
    ORDER BY id DESC LIMIT 1
""")
row = c.fetchone()
print("Booked appointment:", dict(row) if row else "None")
conn.close()
PYEOF

curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "2"}'
python3 - << 'PYEOF'
from app.database import get_sqlite_connection
conn = get_sqlite_connection()
c = conn.cursor()
c.execute("""
    SELECT id, patient_name, patient_phone, appointment_time, doctor_id, status 
    FROM appointments 
    WHERE patient_phone = '919999999999' 
    ORDER BY id DESC LIMIT 1
""")
row = c.fetchone()
print("Booked appointment:", dict(row) if row else "None")
conn.close()
PYEOF

# 1. Ask for slots or book directly with Doctor 1
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "Book appointment tomorrow at 10:30 am"}'
# 2. Select Doctor 1 (Dr. Rohan Mehta)
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "1"}'
# 1. Check bookings
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "What appointments do I have booked"}'
# 2. Cancel booking
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999999", "name": "Asha", "message": "Cancel my appointment"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "Available slots tomorrow"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "1"}'
cd /home/ihsaan/clinic-autopilot/whatsapp-bridge
cat .env 2>/dev/null || cat config.js 2>/dev/null || grep -rn "http" .
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "Available slots tomorrow"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "918888888888", "name": "Vikram", "message": "1"}'
sed -n '1,60p' /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js
sed -n '61,120p' /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js
sed -n '121,180p' /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js
cp /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js.bak
node - << 'JSEOF'
const fs = require('fs');
const filePath = '/home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js';
let content = fs.readFileSync(filePath, 'utf8');

// 1. Update URLs to point to local port 8001
content = content.replace(
  "const WEBHOOK_URL = 'https://clinic-autopilot.onrender.com/api/doctor/whatsapp-webhook';",
  "const WEBHOOK_URL = process.env.WEBHOOK_URL || 'http://127.0.0.1:8001/api/doctor/whatsapp-webhook';"
);
content = content.replace(
  "const VOICE_WEBHOOK_URL = 'https://clinic-autopilot.onrender.com/api/doctor/whatsapp-voice-webhook';",
  "const VOICE_WEBHOOK_URL = process.env.VOICE_WEBHOOK_URL || 'http://127.0.0.1:8001/api/doctor/whatsapp-voice-webhook';\nconst WEBHOOK_SECRET = process.env.WEBHOOK_SECRET || 'prod_shared_secret_clinic_autopilot_2026';"
);

// 2. Add X-Webhook-Secret to voice axios call
content = content.replace(
  'headers: { "Content-Type": "application/json" },',
  'headers: { "Content-Type": "application/json", "X-Webhook-Secret": WEBHOOK_SECRET },'
);

// 3. Add X-Webhook-Secret to text axios call
content = content.replace(
  "headers: { 'Content-Type': 'application/json' },",
  "headers: { 'Content-Type': 'application/json', 'X-Webhook-Secret': WEBHOOK_SECRET },"
);

fs.writeFileSync(filePath, content);
console.log('✅ server.js successfully updated with local endpoint and auth secret.');
JSEOF

git diff /home/ihsaan/clinic-autopilot/whatsapp-bridge/server.js
python3 -c "import main"
uvicorn main:app --host 127.0.0.1 --port 8001 --reload
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999991", "name": "PatientA", "message": "Book appointment tomorrow at 10:00 am"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999992", "name": "PatientB", "message": "Book appointment tomorrow at 10:00 am"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999991", "name": "PatientA", "message": "Cancel my appointment"}'
python3 - << 'PYEOF'
from app.database import get_sqlite_connection
conn = get_sqlite_connection()
c = conn.cursor()
c.execute("SELECT id, patient_name, patient_phone, status FROM appointments ORDER BY id DESC LIMIT 2")
print("Recent appointments:", [dict(r) for r in c.fetchall()])
conn.close()
PYEOF

curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919567826305", "name": "Tester", "message": "This is an emergency, I need to talk to a human receptionist right now"}'
curl -i -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919567826305", "name": "Tester", "message": "Are you there?"}'
git status
# Select Doctor 1
curl -s -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999991", "name": "PatientA", "message": "1"}'
# Select Slot 1 (e.g., 10:00 AM)
curl -s -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999991", "name": "PatientA", "message": "1"}'
curl -s -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999992", "name": "PatientB", "message": "1"}'
curl -s -X POST http://127.0.0.1:8001/api/doctor/whatsapp-webhook   -H "Content-Type: application/json"   -H "X-Webhook-Secret: prod_shared_secret_clinic_autopilot_2026"   -d '{"phone": "919999999991", "name": "PatientA", "message": "Cancel my appointment"}'
git add app/auth.py app/static/index.html whatsapp-bridge/server.js app/billing_router.py app/license_manager.py init_db.py migrate_mumbai_v2.py
git commit -m "fix: bypass admin secret prompt, configure local bridge env and auth headers"
git push origin main
git remote -v
# Using HTTPS:
git remote add origin https://github.com/<your-username>/<your-repo-name>.git
# Or using SSH:
git remote add origin git@github.com:<your-username>/<your-repo-name>.git
git remote -v
git remote add origin https://github.com/ihsaan/clinic-autopilot.git
git push -u origin main
git remote remove origin 2>/dev/null
git remote add origin https://github.com/ihsaanbuilds-ai/Clinic-Autopilot.git
git push -u origin main
git pull --rebase origin main
git push origin main
git rebase --abort
mv app/evolution_router.py app/evolution_router.py.bak
git pull origin main --rebase
git push -u origin main
# 1. Abort the broken rebase
git rebase --abort
# 2. Make sure node_modules is ignored and untracked
echo "node_modules/" >> .gitignore
echo "whatsapp-bridge/node_modules/" >> .gitignore
git rm -r --cached whatsapp-bridge/node_modules/ 2>/dev/null
# 3. Commit your working local changes
git add app/auth.py app/static/index.html whatsapp-bridge/server.js .gitignore
git commit -m "fix: bypass admin prompt, update bridge, and untrack node_modules" || true
# 4. Force push cleanly to GitHub
git push -u origin main --force
python3 - << 'PYEOF'
import inspect
from app import auth, config

print("--- AUTH CONFIG ---")
for key in ["ADMIN_KEY", "ADMIN_SECRET", "ADMIN_PASSWORD", "SECRET_KEY"]:
    val = getattr(config, key, None)
    if val:
        print(f"{key}: {val}")

print("\n--- AUTH MODULE ---")
print(inspect.getsource(auth))
PYEOF

python3 - << 'PYEOF'
path = "app/auth.py"
content = """import os
from fastapi import Header

def verify_admin(x_admin_secret: str = Header(None), admin_token: str = None) -> bool:
    # Admin authentication check bypassed
    return True
"""
with open(path, "w") as f:
    f.write(content)
print("✅ Backend admin check disabled in app/auth.py")
PYEOF

grep -rn "Admin authentication required" static/ templates/ app/ 2>/dev/null || grep -rn "prompt(" static/ templates/ 2>/dev/null
sed -n '220,260p' app/static/index.html
python3 - << 'PYEOF'
path = "app/static/index.html"
with open(path, "r") as f:
    html = f.read()

# Replace getAdminToken to return an empty string without prompting
old_token_fn = """        function getAdminToken() {
            let token = localStorage.getItem('adminSecret');
            if (!token) {
                token = window.prompt('Enter the admin secret to access this dashboard:');
                if (token) localStorage.setItem('adminSecret', token);
            }
            return token || '';
        }"""

new_token_fn = """        function getAdminToken() {
            return '';
        }"""

# Replace apiFetch to remove alerts and token rejection logic
old_fetch_fn = """        async function apiFetch(url, options) {
            options = options || {};
            options.headers = Object.assign({ 'X-Admin-Secret': getAdminToken() }, options.headers || {});
            const res = await fetch(url, options);
            if (res.status === 401 || res.status === 503) {
                localStorage.removeItem('adminSecret');
                alert('Admin authentication required. Please reload and enter the correct secret.');
            }
            return res;
        }"""

new_fetch_fn = """        async function apiFetch(url, options) {
            options = options || {};
            return await fetch(url, options);
        }"""

if old_token_fn in html and old_fetch_fn in html:
    html = html.replace(old_token_fn, new_token_fn).replace(old_fetch_fn, new_fetch_fn)
    with open(path, "w") as f:
        f.write(html)
    print("✅ Frontend auth prompts removed from app/static/index.html")
else:
    # Fallback regex substitution if formatting differs
    import re
    html = re.sub(r'function getAdminToken\(\)\s*\{[\s\S]*?return token \|\| \'\'\;\s*\}', 'function getAdminToken() { return ""; }', html)
    html = re.sub(r'async function apiFetch\(url, options\)\s*\{[\s\S]*?return res;\s*\}', 'async function apiFetch(url, options) { return await fetch(url, options || {}); }', html)
    with open(path, "w") as f:
        f.write(html)
    print("✅ Frontend auth prompts removed via regex match")
PYEOF

# In your FastAPI terminal: Stop with Ctrl+C, then restart:
uvicorn main:app --host 127.0.0.1 --port 8001 --reload
fuser -k 8001/tcp
kill -9 $(lsof -t -i:8001)
uvicorn main:app --host 127.0.0.1 --port 8001 --reload
ls -l main.py app/main.py 2>/dev/null
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
sudo apt install ~/Downloads/claude-desktop_amd64.deb
claude-desktop
agy
free -h
lsblk -o NAME,SIZE,FSTYPE,PARTLABEL,MOUNTPOINT
sudo fdisk -l
ls /boot/efi/EFI
curl -sSL https://raw.githubusercontent.com/neur0map/ryoku-arch/main/keys/ryoku-release-key.pub.asc | gpg --import
gpg --fingerprint "Ryoku Releases"
gpg --verify ryoku-<date>-x86_64.iso.sig ryoku-<date>-x86_64.iso
