"""Prescriptions repository - manages prescriptions and medicines."""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id

async def create_prescription(
    appointment_id: int,
    doctor_id: int,
    patient_id: int,
    medicines: List[Dict[str, str]],
    notes: str = "",
    clinic_id: str = None
) -> Dict[str, Any]:
    """Create a new prescription."""
    prescription_id = await execute_insert(
        """
        INSERT INTO prescriptions 
            (appointment_id, doctor_id, patient_id, medicines, notes, created_at)
        VALUES (:appointment_id, :doctor_id, :patient_id, :medicines, :notes, NOW())
        RETURNING id
        """,
        {
            "appointment_id": appointment_id,
            "doctor_id": doctor_id,
            "patient_id": patient_id,
            "medicines": medicines,
            "notes": notes
        },
        clinic_id
    )
    
    return await get_prescription(prescription_id, clinic_id)

async def get_prescription(prescription_id: int, clinic_id: str = None) -> Optional[Dict[str, Any]]:
    """Get prescription by ID."""
    row = await fetch_one(
        "SELECT * FROM prescriptions WHERE id = :id",
        {"id": prescription_id},
        clinic_id
    )
    return row

async def list_prescriptions_for_patient(
    patient_id: int,
    clinic_id: str = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """List all prescriptions for a patient."""
    rows = await fetch_all(
        """
        SELECT p.*, a.starts_at as appointment_date, d.name as doctor_name
        FROM prescriptions p
        JOIN appointments a ON p.appointment_id = a.id
        JOIN doctors d ON p.doctor_id = d.id
        WHERE p.patient_id = :patient_id
        ORDER BY a.starts_at DESC
        LIMIT :limit
        """,
        {"patient_id": patient_id, "limit": limit},
        clinic_id
    )
    return rows

async def get_prescriptions_for_appointment(
    appointment_id: int,
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Get prescriptions for a specific appointment."""
    rows = await fetch_all(
        "SELECT * FROM prescriptions WHERE appointment_id = :appointment_id",
        {"appointment_id": appointment_id},
        clinic_id
    )
    return rows