"""Patient repository - manages patient records."""
from typing import List, Optional, Dict, Any
from datetime import datetime
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import Patient

async def get_or_create_patient(phone: str, name: str = None, clinic_id: str = None) -> Patient:
    """Get existing patient or create new one."""
    # Normalize phone (last 10 digits for matching)
    phone_normalized = phone.replace("whatsapp:", "").replace("+", "").strip()[-10:]
    
    row = await fetch_one(
        "SELECT * FROM patients WHERE phone LIKE :phone",
        {"phone": f"%{phone_normalized}"},
        clinic_id
    )
    
    if row:
        # Update name if provided and not set
        if name and not row.get("name"):
            await execute(
                "UPDATE patients SET name = :name WHERE id = :id",
                {"name": name, "id": row["id"]},
                clinic_id
            )
            row["name"] = name
        return Patient(**row)
    
    # Create new patient
    patient_id = await execute_insert(
        """
        INSERT INTO patients (phone, name, created_at)
        VALUES (:phone, :name, NOW())
        RETURNING id
        """,
        {"phone": phone, "name": name},
        clinic_id
    )
    
    row = await fetch_one("SELECT * FROM patients WHERE id = :id", {"id": patient_id}, clinic_id)
    return Patient(**row)

async def get_patient_by_id(patient_id: int, clinic_id: str = None) -> Optional[Patient]:
    """Get patient by ID."""
    row = await fetch_one(
        "SELECT * FROM patients WHERE id = :id",
        {"id": patient_id},
        clinic_id
    )
    return Patient(**row) if row else None

async def get_patient_by_phone(phone: str, clinic_id: str = None) -> Optional[Patient]:
    """Get patient by phone number."""
    phone_normalized = phone.replace("whatsapp:", "").replace("+", "").strip()[-10:]
    row = await fetch_one(
        "SELECT * FROM patients WHERE phone LIKE :phone",
        {"phone": f"%{phone_normalized}"},
        clinic_id
    )
    return Patient(**row) if row else None

async def update_patient_name(patient_id: int, name: str, clinic_id: str = None) -> bool:
    """Update patient name."""
    result = await execute(
        "UPDATE patients SET name = :name WHERE id = :id",
        {"name": name, "id": patient_id},
        clinic_id
    )
    return result > 0

async def search_patients(query: str, limit: int = 20, clinic_id: str = None) -> List[Patient]:
    """Search patients by name or phone."""
    rows = await fetch_all(
        """
        SELECT * FROM patients 
        WHERE name ILIKE :query OR phone LIKE :phone_query
        ORDER BY created_at DESC
        LIMIT :limit
        """,
        {"query": f"%{query}%", "phone_query": f"%{query}%", "limit": limit},
        clinic_id
    )
    return [Patient(**row) for row in rows]

async def get_patient_appointment_history(patient_id: int, clinic_id: str = None) -> List[Dict]:
    """Get all appointments for a patient."""
    rows = await fetch_all(
        """
        SELECT a.*, d.name as doctor_name
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        WHERE a.patient_id = :patient_id
        ORDER BY a.starts_at DESC
        """,
        {"patient_id": patient_id},
        clinic_id
    )
    return rows