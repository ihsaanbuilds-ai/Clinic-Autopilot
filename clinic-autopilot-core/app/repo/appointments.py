"""Appointments repository - manages appointment booking, cancellation, and queries."""
from typing import List, Optional, Dict, Any
from datetime import datetime, date, time, timedelta
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import Appointment, AppointmentStatus, AppointmentSource

async def create_appointment(
    doctor_id: int,
    patient_id: int,
    starts_at: datetime,
    ends_at: datetime,
    status: AppointmentStatus = AppointmentStatus.BOOKED,
    source: AppointmentSource = AppointmentSource.WHATSAPP,
    clinic_id: str = None
) -> Appointment:
    """Create a new appointment. Fails if slot is already booked (unique constraint)."""
    appointment_id = await execute_insert(
        """
        INSERT INTO appointments 
            (doctor_id, patient_id, starts_at, ends_at, status, source, created_at)
        VALUES (:doctor_id, :patient_id, :starts_at, :ends_at, :status, :source, NOW())
        RETURNING id
        """,
        {
            "doctor_id": doctor_id,
            "patient_id": patient_id,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "status": status.value,
            "source": source.value,
        },
        clinic_id
    )
    
    return await get_appointment(appointment_id, clinic_id)

async def get_appointment(appointment_id: int, clinic_id: str = None) -> Optional[Appointment]:
    """Get appointment by ID with denormalized fields."""
    row = await fetch_one(
        """
        SELECT a.*, d.name as doctor_name, p.name as patient_name, p.phone as patient_phone
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        JOIN patients p ON a.patient_id = p.id
        WHERE a.id = :id
        """,
        {"id": appointment_id},
        clinic_id
    )
    return Appointment(**row) if row else None

async def get_appointment_by_id_simple(appointment_id: int, clinic_id: str = None) -> Optional[Dict]:
    """Get raw appointment row."""
    return await fetch_one(
        "SELECT * FROM appointments WHERE id = :id",
        {"id": appointment_id},
        clinic_id
    )

async def update_appointment_status(
    appointment_id: int,
    status: AppointmentStatus,
    cancel_reason: str = None,
    clinic_id: str = None
) -> bool:
    """Update appointment status."""
    params = {"id": appointment_id, "status": status.value}
    query = "UPDATE appointments SET status = :status"
    
    if cancel_reason:
        query += ", cancel_reason = :cancel_reason"
        params["cancel_reason"] = cancel_reason
    
    query += " WHERE id = :id"
    
    result = await execute(query, params, clinic_id)
    return result > 0

async def cancel_appointment(
    appointment_id: int,
    reason: str = "patient_request",
    clinic_id: str = None
) -> bool:
    """Cancel an appointment."""
    return await update_appointment_status(
        appointment_id,
        AppointmentStatus.CANCELLED,
        cancel_reason=reason,
        clinic_id=clinic_id
    )

async def complete_appointment(appointment_id: int, clinic_id: str = None) -> bool:
    """Mark appointment as completed."""
    return await update_appointment_status(
        appointment_id,
        AppointmentStatus.COMPLETED,
        clinic_id=clinic_id
    )

async def mark_no_show(appointment_id: int, clinic_id: str = None) -> bool:
    """Mark appointment as no-show."""
    return await update_appointment_status(
        appointment_id,
        AppointmentStatus.NO_SHOW,
        clinic_id=clinic_id
    )

async def reschedule_appointment(
    appointment_id: int,
    new_starts_at: datetime,
    new_ends_at: datetime,
    clinic_id: str = None
) -> bool:
    """Reschedule an appointment to a new time."""
    result = await execute(
        """
        UPDATE appointments 
        SET starts_at = :starts_at, ends_at = :ends_at, status = 'confirmed'
        WHERE id = :id
        """,
        {"id": appointment_id, "starts_at": new_starts_at, "ends_at": new_ends_at},
        clinic_id
    )
    return result > 0

async def list_upcoming_for_patient(
    patient_id: int,
    clinic_id: str = None,
    include_cancelled: bool = False
) -> List[Appointment]:
    """List upcoming appointments for a patient."""
    query = """
        SELECT a.*, d.name as doctor_name, p.name as patient_name, p.phone as patient_phone
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        JOIN patients p ON a.patient_id = p.id
        WHERE a.patient_id = :patient_id
        AND a.starts_at >= NOW()
    """
    params = {"patient_id": patient_id}
    
    if not include_cancelled:
        query += " AND a.status NOT IN ('cancelled', 'no_show')"
    
    query += " ORDER BY a.starts_at ASC"
    
    rows = await fetch_all(query, params, clinic_id)
    return [Appointment(**row) for row in rows]

async def list_appointments_for_date(
    target_date: date,
    doctor_id: int = None,
    clinic_id: str = None,
    status_filter: List[AppointmentStatus] = None
) -> List[Appointment]:
    """List all appointments for a specific date."""
    query = """
        SELECT a.*, d.name as doctor_name, p.name as patient_name, p.phone as patient_phone
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        JOIN patients p ON a.patient_id = p.id
        WHERE DATE(a.starts_at AT TIME ZONE :timezone) = :target_date
    """
    params = {"target_date": target_date, "timezone": "Asia/Kolkata"}
    
    if doctor_id:
        query += " AND a.doctor_id = :doctor_id"
        params["doctor_id"] = doctor_id
    
    if status_filter:
        placeholders = ", ".join([f":status_{i}" for i in range(len(status_filter))])
        query += f" AND a.status IN ({placeholders})"
        for i, s in enumerate(status_filter):
            params[f"status_{i}"] = s.value
    
    query += " ORDER BY a.starts_at ASC"
    
    rows = await fetch_all(query, params, clinic_id)
    return [Appointment(**row) for row in rows]

async def get_appointments_for_doctor_date(
    doctor_id: int,
    target_date: date,
    clinic_id: str = None
) -> List[Appointment]:
    """Get confirmed/booked appointments for a doctor on a specific date."""
    return await list_appointments_for_date(
        target_date,
        doctor_id=doctor_id,
        clinic_id=clinic_id,
        status_filter=[AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED, AppointmentStatus.COMPLETED]
    )

async def check_slot_available(
    doctor_id: int,
    starts_at: datetime,
    ends_at: datetime,
    clinic_id: str = None
) -> bool:
    """Check if a time slot is available for a doctor."""
    row = await fetch_one(
        """
        SELECT 1 FROM appointments
        WHERE doctor_id = :doctor_id
        AND status IN ('booked', 'confirmed', 'completed')
        AND starts_at < :ends_at
        AND ends_at > :starts_at
        LIMIT 1
        """,
        {"doctor_id": doctor_id, "starts_at": starts_at, "ends_at": ends_at},
        clinic_id
    )
    return row is None

async def get_todays_appointments(clinic_id: str = None) -> List[Appointment]:
    """Get all appointments for today."""
    today = datetime.now().date()
    return await list_appointments_for_date(today, clinic_id=clinic_id)

async def get_week_appointments(clinic_id: str = None) -> List[Appointment]:
    """Get all appointments for the next 7 days."""
    query = """
        SELECT a.*, d.name as doctor_name, p.name as patient_name, p.phone as patient_phone
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        JOIN patients p ON a.patient_id = p.id
        WHERE a.starts_at >= NOW()
        AND a.starts_at < NOW() + INTERVAL '7 days'
        AND a.status NOT IN ('cancelled', 'no_show')
        ORDER BY a.starts_at ASC
    """
    rows = await fetch_all(query, {}, clinic_id)
    return [Appointment(**row) for row in rows]

async def sweep_completed_appointments(clinic_id: str = None) -> List[int]:
    """Mark past appointments as completed. Returns list of updated appointment IDs."""
    query = """
        UPDATE appointments
        SET status = 'completed'
        WHERE status IN ('booked', 'confirmed')
        AND ends_at < NOW()
        AND followed_up_at IS NULL
        RETURNING id
    """
    result = await execute(query, {}, clinic_id)
    # Note: RETURNING id requires PostgreSQL 14+ and asyncpg
    # For compatibility, we fetch the IDs separately
    rows = await fetch_all(
        """
        SELECT id FROM appointments
        WHERE status = 'completed'
        AND ends_at < NOW()
        AND followed_up_at IS NULL
        AND updated_at > NOW() - INTERVAL '1 minute'
        """,
        {},
        clinic_id
    )
    return [row["id"] for row in rows]

async def list_awaiting_followup(days_ago: int, clinic_id: str = None) -> List[Dict]:
    """List appointments that need post-consult followup."""
    target_date = (datetime.now() - timedelta(days=days_ago)).date()
    rows = await fetch_all(
        """
        SELECT a.id, a.patient_id, a.doctor_id, a.starts_at, d.name as doctor_name, p.name as patient_name, p.phone as patient_phone
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        JOIN patients p ON a.patient_id = p.id
        LEFT JOIN post_consultations pc ON a.id = pc.appointment_id
        WHERE DATE(a.starts_at AT TIME ZONE 'Asia/Kolkata') = :target_date
        AND a.status IN ('confirmed', 'completed', 'arrived')
        AND pc.id IS NULL
        """,
        {"target_date": target_date},
        clinic_id
    )
    return rows

async def mark_followed_up(appointment_id: int, clinic_id: str = None) -> bool:
    """Mark appointment as followed up."""
    result = await execute(
        "UPDATE appointments SET followed_up_at = NOW() WHERE id = :id",
        {"id": appointment_id},
        clinic_id
    )
    return result > 0

async def get_appointment_stats(target_date: date = None, clinic_id: str = None) -> Dict[str, int]:
    """Get appointment statistics for a date."""
    if target_date is None:
        target_date = datetime.now().date()
    
    rows = await fetch_all(
        """
        SELECT status, COUNT(*) as count
        FROM appointments
        WHERE DATE(appointment_time AT TIME ZONE 'Asia/Kolkata') = :target_date
        GROUP BY status
        """,
        {"target_date": target_date},
        clinic_id
    )
    return {row["status"]: row["count"] for row in rows}