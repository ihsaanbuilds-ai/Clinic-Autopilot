"""Settings repository - manages clinic settings and license."""
from typing import Dict, Any, Optional
import json
from app.repo.base import fetch_one, execute, require_clinic_id

async def get_setting(key: str, clinic_id: str = None) -> Optional[Any]:
    """Get a setting value by key."""
    row = await fetch_one(
        "SELECT value FROM settings WHERE key = :key",
        {"key": key},
        clinic_id
    )
    if row and row["value"]:
        return row["value"] if isinstance(row["value"], dict) else json.loads(row["value"])
    return None

async def set_setting(key: str, value: Any, clinic_id: str = None) -> bool:
    """Set a setting value."""
    value_json = json.dumps(value) if not isinstance(value, (str, int, float, bool)) else value
    
    result = await execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (:key, :value, NOW())
        ON CONFLICT (key) DO UPDATE SET
            value = :value,
            updated_at = NOW()
        """,
        {"key": key, "value": value_json},
        clinic_id
    )
    return result > 0

async def get_all_settings(clinic_id: str = None) -> Dict[str, Any]:
    """Get all settings as a dictionary."""
    rows = await fetch_all("SELECT key, value FROM settings", {}, clinic_id)
    settings = {}
    for row in rows:
        val = row["value"]
        settings[row["key"]] = val if isinstance(val, dict) else json.loads(val) if val else None
    return settings

async def get_license_info(clinic_id: str = None) -> Optional[Dict[str, Any]]:
    """Get license information."""
    row = await fetch_one(
        "SELECT * FROM license WHERE id = 1",
        {},
        clinic_id
    )
    return dict(row) if row else None

async def update_license(
    plan: str = None,
    status: str = None,
    expires_at: str = None,
    grace_until: str = None,
    razorpay_subscription_id: str = None,
    clinic_id: str = None
) -> bool:
    """Update license information."""
    updates = []
    params = {}
    
    if plan is not None:
        updates.append("plan = :plan")
        params["plan"] = plan
    if status is not None:
        updates.append("status = :status")
        params["status"] = status
    if expires_at is not None:
        updates.append("expires_at = :expires_at")
        params["expires_at"] = expires_at
    if grace_until is not None:
        updates.append("grace_until = :grace_until")
        params["grace_until"] = grace_until
    if razorpay_subscription_id is not None:
        updates.append("razorpay_subscription_id = :razorpay_subscription_id")
        params["razorpay_subscription_id"] = razorpay_subscription_id
    
    if not updates:
        return True
    
    updates.append("updated_at = NOW()")
    query = f"UPDATE license SET {', '.join(updates)} WHERE id = 1"
    
    result = await execute(query, params, clinic_id)
    return result > 0

async def check_license_valid(clinic_id: str = None) -> bool:
    """Check if license is valid (active or in grace period)."""
    license_info = await get_license_info(clinic_id)
    if not license_info:
        return False
    
    status = license_info.get("status")
    if status == "active":
        return True
    
    if status == "grace":
        grace_until = license_info.get("grace_until")
        if grace_until:
            from datetime import datetime
            return datetime.now() < datetime.fromisoformat(grace_until.replace("Z", "+00:00"))
    
    return False

async def get_blocked_dates(doctor_id: int = None, clinic_id: str = None) -> List[Dict[str, Any]]:
    """Get blocked dates for a doctor or all doctors."""
    query = "SELECT * FROM blocked_dates"
    params = {}
    
    if doctor_id:
        query += " WHERE doctor_id = :doctor_id"
        params["doctor_id"] = doctor_id
    
    query += " ORDER BY blocked_date"
    rows = await fetch_all(query, params, clinic_id)
    return rows

async def block_date(doctor_id: int, blocked_date: str, reason: str = None, clinic_id: str = None) -> bool:
    """Block a date for a doctor."""
    result = await execute(
        """
        INSERT INTO blocked_dates (doctor_id, blocked_date, reason, created_at)
        VALUES (:doctor_id, :blocked_date, :reason, NOW())
        ON CONFLICT DO NOTHING
        """,
        {"doctor_id": doctor_id, "blocked_date": blocked_date, "reason": reason},
        clinic_id
    )
    return result > 0

async def unblock_date(doctor_id: int, blocked_date: str, clinic_id: str = None) -> bool:
    """Unblock a date for a doctor."""
    result = await execute(
        "DELETE FROM blocked_dates WHERE doctor_id = :doctor_id AND blocked_date = :blocked_date",
        {"doctor_id": doctor_id, "blocked_date": blocked_date},
        clinic_id
    )
    return result > 0

async def is_date_blocked(doctor_id: int, check_date: str, clinic_id: str = None) -> bool:
    """Check if a date is blocked for a doctor."""
    row = await fetch_one(
        "SELECT 1 FROM blocked_dates WHERE doctor_id = :doctor_id AND blocked_date = :check_date",
        {"doctor_id": doctor_id, "check_date": check_date},
        clinic_id
    )
    return row is not None