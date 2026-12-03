"""Waitlist repository - manages waitlist entries and slot offers."""
from typing import List, Optional, Dict, Any
from datetime import datetime, date, timedelta
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import WaitlistEntry, WaitlistStatus

async def add_to_waitlist(
    patient_id: int,
    doctor_id: int,
    preferred_date: date,
    preferred_start_min: int = None,
    preferred_end_min: int = None,
    clinic_id: str = None
) -> WaitlistEntry:
    """Add a patient to the waitlist."""
    waitlist_id = await execute_insert(
        """
        INSERT INTO waitlist_entries 
            (patient_id, doctor_id, preferred_date, preferred_start_min, preferred_end_min, status, created_at)
        VALUES (:patient_id, :doctor_id, :preferred_date, :preferred_start_min, :preferred_end_min, 'waiting', NOW())
        RETURNING id
        """,
        {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "preferred_date": preferred_date,
            "preferred_start_min": preferred_start_min,
            "preferred_end_min": preferred_end_min,
        },
        clinic_id
    )
    
    return await get_waitlist_entry(waitlist_id, clinic_id)

async def get_waitlist_entry(waitlist_id: int, clinic_id: str = None) -> Optional[WaitlistEntry]:
    """Get waitlist entry by ID with denormalized fields."""
    row = await fetch_one(
        """
        SELECT w.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM waitlist_entries w
        JOIN patients p ON w.patient_id = p.id
        JOIN doctors d ON w.doctor_id = d.id
        WHERE w.id = :id
        """,
        {"id": waitlist_id},
        clinic_id
    )
    return WaitlistEntry(**row) if row else None

async def get_waitlist_entry_simple(waitlist_id: int, clinic_id: str = None) -> Optional[Dict]:
    """Get raw waitlist entry."""
    return await fetch_one(
        "SELECT * FROM waitlist_entries WHERE id = :id",
        {"id": waitlist_id},
        clinic_id
    )

async def list_waiting_for_doctor_date(
    doctor_id: int,
    preferred_date: date,
    limit: int = 50,
    clinic_id: str = None
) -> List[WaitlistEntry]:
    """List waiting patients for a doctor on a specific date, ordered by priority."""
    rows = await fetch_all(
        """
        SELECT w.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM waitlist_entries w
        JOIN patients p ON w.patient_id = p.id
        JOIN doctors d ON w.doctor_id = d.id
        WHERE w.doctor_id = :doctor_id
        AND w.preferred_date = :preferred_date
        AND w.status = 'waiting'
        ORDER BY w.created_at ASC
        LIMIT :limit
        """,
        {"doctor_id": doctor_id, "preferred_date": preferred_date, "limit": limit},
        clinic_id
    )
    return [WaitlistEntry(**row) for row in rows]

async def find_matching_waitlist(
    doctor_id: int,
    target_date: date,
    slot_time: str = None,  # HH:MM format
    clinic_id: str = None
) -> Optional[WaitlistEntry]:
    """Find the best matching waitlist entry for a freed slot."""
    # Parse slot time to minutes
    slot_min = None
    if slot_time:
        hour, minute = map(int, slot_time.split(":"))
        slot_min = hour * 60 + minute
    
    query = """
        SELECT w.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM waitlist_entries w
        JOIN patients p ON w.patient_id = p.id
        JOIN doctors d ON w.doctor_id = d.id
        WHERE w.doctor_id = :doctor_id
        AND w.preferred_date = :target_date
        AND w.status = 'waiting'
    """
    params = {"doctor_id": doctor_id, "target_date": target_date}
    
    if slot_min is not None:
        query += " AND (w.preferred_start_min IS NULL OR w.preferred_start_min <= :slot_min)"
        query += " AND (w.preferred_end_min IS NULL OR w.preferred_end_min >= :slot_min)"
        params["slot_min"] = slot_min
    
    query += " ORDER BY w.created_at ASC LIMIT 1"
    
    row = await fetch_one(query, params, clinic_id)
    return WaitlistEntry(**row) if row else None

async def offer_slot_to_waitlist(
    waitlist_id: int,
    offered_for: datetime,
    ttl_minutes: int = 30,
    clinic_id: str = None
) -> bool:
    """Offer a slot to a waitlist patient."""
    offered_until = offered_for + timedelta(minutes=ttl_minutes)
    
    result = await execute(
        """
        UPDATE waitlist_entries
        SET status = 'offered', offered_for = :offered_for, offered_until = :offered_until
        WHERE id = :id AND status = 'waiting'
        """,
        {"id": waitlist_id, "offered_for": offered_for, "offered_until": offered_until},
        clinic_id
    )
    return result > 0

async def claim_waitlist_offer(waitlist_id: int, clinic_id: str = None) -> Optional[WaitlistEntry]:
    """Claim a waitlist offer (patient confirms)."""
    result = await execute(
        """
        UPDATE waitlist_entries
        SET status = 'booked'
        WHERE id = :id AND status = 'offered'
        """,
        {"id": waitlist_id},
        clinic_id
    )
    if result > 0:
        return await get_waitlist_entry(waitlist_id, clinic_id)
    return None

async def expire_waitlist_offer(waitlist_id: int, clinic_id: str = None) -> bool:
    """Expire a waitlist offer (patient didn't respond in time)."""
    result = await execute(
        """
        UPDATE waitlist_entries
        SET status = 'expired'
        WHERE id = :id AND status = 'offered'
        """,
        {"id": waitlist_id},
        clinic_id
    )
    return result > 0

async def get_expired_offers(clinic_id: str = None) -> List[WaitlistEntry]:
    """Get all expired waitlist offers."""
    rows = await fetch_all(
        """
        SELECT w.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM waitlist_entries w
        JOIN patients p ON w.patient_id = p.id
        JOIN doctors d ON w.doctor_id = d.id
        WHERE w.status = 'offered'
        AND w.offered_until < NOW()
        """,
        {},
        clinic_id
    )
    return [WaitlistEntry(**row) for row in rows]

async def cancel_waitlist_entry(waitlist_id: int, clinic_id: str = None) -> bool:
    """Cancel a waitlist entry."""
    result = await execute(
        """
        UPDATE waitlist_entries
        SET status = 'cancelled'
        WHERE id = :id AND status IN ('waiting', 'offered')
        """,
        {"id": waitlist_id},
        clinic_id
    )
    return result > 0

async def set_waitlist_status(waitlist_id: int, status: WaitlistStatus, clinic_id: str = None) -> bool:
    """Set waitlist entry status."""
    result = await execute(
        "UPDATE waitlist_entries SET status = :status WHERE id = :id",
        {"id": waitlist_id, "status": status.value},
        clinic_id
    )
    return result > 0

async def get_patient_waitlist_entries(patient_id: int, clinic_id: str = None) -> List[WaitlistEntry]:
    """Get all waitlist entries for a patient."""
    rows = await fetch_all(
        """
        SELECT w.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM waitlist_entries w
        JOIN patients p ON w.patient_id = p.id
        JOIN doctors d ON w.doctor_id = d.id
        WHERE w.patient_id = :patient_id
        ORDER BY w.created_at DESC
        """,
        {"patient_id": patient_id},
        clinic_id
    )
    return [WaitlistEntry(**row) for row in rows]

async def get_waitlist_stats(target_date: date = None, clinic_id: str = None) -> Dict[str, int]:
    """Get waitlist statistics."""
    if target_date is None:
        target_date = datetime.now().date()
    
    rows = await fetch_all(
        """
        SELECT status, COUNT(*) as count
        FROM waitlist_entries
        WHERE preferred_date = :target_date
        GROUP BY status
        """,
        {"target_date": target_date},
        clinic_id
    )
    return {row["status"]: row["count"] for row in rows}

async def promote_waitlist_for_slot(
    doctor_id: int,
    target_date: date,
    slot_time: str,
    clinic_id: str = None
) -> Optional[WaitlistEntry]:
    """Auto-promote the next waitlist patient for a freed slot."""
    # Find matching waitlist entry
    entry = await find_matching_waitlist(doctor_id, target_date, slot_time, clinic_id)
    if not entry:
        return None
    
    # Offer the slot
    offered_for = datetime.combine(target_date, datetime.strptime(slot_time, "%H:%M").time())
    success = await offer_slot_to_waitlist(entry.id, offered_for, clinic_id=clinic_id)
    
    if success:
        return await get_waitlist_entry(entry.id, clinic_id)
    return None