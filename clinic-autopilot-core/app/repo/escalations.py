"""Escalations repository - manages staff escalations and emergency alerts."""
from typing import List, Optional, Dict, Any
from datetime import datetime
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import Escalation, EscalationKind, EscalationPriority, EscalationStatus

async def create_escalation(
    phone: str,
    patient_id: int = None,
    kind: EscalationKind = EscalationKind.EMERGENCY,
    priority: EscalationPriority = EscalationPriority.HIGH,
    message: str = "",
    clinic_id: str = None
) -> Escalation:
    """Create a new escalation."""
    escalation_id = await execute_insert(
        """
        INSERT INTO escalations 
            (phone, patient_id, kind, priority, message, status, created_at)
        VALUES (:phone, :patient_id, :kind, :priority, :message, 'open', NOW())
        RETURNING id
        """,
        {
            "phone": phone,
            "patient_id": patient_id,
            "kind": kind.value,
            "priority": priority.value,
            "message": message,
        },
        clinic_id
    )
    
    return await get_escalation(escalation_id, clinic_id)

async def get_escalation(escalation_id: int, clinic_id: str = None) -> Optional[Escalation]:
    """Get escalation by ID."""
    row = await fetch_one(
        "SELECT * FROM escalations WHERE id = :id",
        {"id": escalation_id},
        clinic_id
    )
    return Escalation(**row) if row else None

async def get_pending_escalations(clinic_id: str = None) -> List[Escalation]:
    """Get all open/pending escalations."""
    rows = await fetch_all(
        """
        SELECT * FROM escalations 
        WHERE status IN ('open', 'acknowledged')
        ORDER BY priority DESC, created_at ASC
        """,
        {},
        clinic_id
    )
    return [Escalation(**row) for row in rows]

async def get_escalations_for_phone(phone: str, clinic_id: str = None) -> List[Escalation]:
    """Get all escalations for a phone number."""
    rows = await fetch_all(
        "SELECT * FROM escalations WHERE phone LIKE :phone ORDER BY created_at DESC",
        {"phone": f"%{phone[-10:]}%"},
        clinic_id
    )
    return [Escalation(**row) for row in rows]

async def is_patient_escalated(phone: str, clinic_id: str = None) -> bool:
    """Check if a patient has a pending escalation (bot muted)."""
    phone_tail = phone.replace("whatsapp:", "").replace("+", "").strip()[-10:]
    row = await fetch_one(
        "SELECT 1 FROM escalations WHERE phone LIKE :phone AND status IN ('open', 'acknowledged') LIMIT 1",
        {"phone": f"%{phone_tail}%"},
        clinic_id
    )
    return row is not None

async def acknowledge_escalation(escalation_id: int, clinic_id: str = None) -> bool:
    """Acknowledge an escalation (staff has seen it)."""
    result = await execute(
        "UPDATE escalations SET status = 'acknowledged' WHERE id = :id AND status = 'open'",
        {"id": escalation_id},
        clinic_id
    )
    return result > 0

async def resolve_escalation(escalation_id: int, clinic_id: str = None) -> bool:
    """Resolve an escalation."""
    result = await execute(
        "UPDATE escalations SET status = 'closed' WHERE id = :id",
        {"id": escalation_id},
        clinic_id
    )
    return result > 0

async def resolve_escalation_by_phone(phone: str, clinic_id: str = None) -> bool:
    """Resolve all pending escalations for a phone number."""
    phone_tail = phone.replace("whatsapp:", "").replace("+", "").strip()[-10:]
    result = await execute(
        "UPDATE escalations SET status = 'closed' WHERE phone LIKE :phone AND status IN ('open', 'acknowledged')",
        {"phone": f"%{phone_tail}%"},
        clinic_id
    )
    return result > 0

async def log_emergency_escalation(
    phone: str,
    patient_name: str,
    reason: str,
    clinic_id: str = None
) -> Escalation:
    """Log an emergency escalation with high priority."""
    return await create_escalation(
        phone=phone,
        kind=EscalationKind.EMERGENCY,
        priority=EscalationPriority.HIGH,
        message=f"EMERGENCY: {reason}",
        clinic_id=clinic_id
    )

async def log_feedback_escalation(
    phone: str,
    patient_name: str,
    rating: int,
    appointment_id: int,
    clinic_id: str = None
) -> Escalation:
    """Log a negative feedback escalation."""
    return await create_escalation(
        phone=phone,
        kind=EscalationKind.FEEDBACK,
        priority=EscalationPriority.NORMAL,
        message=f"Patient {patient_name} rated {rating}/5 after appointment #{appointment_id}. Follow up privately.",
        clinic_id=clinic_id
    )

async def get_escalation_stats(clinic_id: str = None) -> Dict[str, int]:
    """Get escalation statistics."""
    rows = await fetch_all(
        "SELECT status, COUNT(*) as count FROM escalations GROUP BY status",
        {},
        clinic_id
    )
    return {row["status"]: row["count"] for row in rows}