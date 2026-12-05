"""Payments repository - manages payments and billing."""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id

async def create_payment(
    appointment_id: int,
    patient_id: int,
    doctor_id: int,
    amount_paise: int,
    method: str = "cash",
    status: str = "pending",
    transaction_id: str = None,
    clinic_id: str = None
) -> Dict[str, Any]:
    """Create a new payment record."""
    payment_id = await execute_insert(
        """
        INSERT INTO payments 
            (appointment_id, patient_id, doctor_id, amount_paise, method, status, transaction_id, created_at)
        VALUES (:appointment_id, :patient_id, :doctor_id, :amount_paise, :method, :status, :transaction_id, NOW())
        RETURNING id
        """,
        {
            "appointment_id": appointment_id,
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "amount_paise": amount_paise,
            "method": method,
            "status": status,
            "transaction_id": transaction_id
        },
        clinic_id
    )
    
    return await get_payment(payment_id, clinic_id)

async def get_payment(payment_id: int, clinic_id: str = None) -> Optional[Dict[str, Any]]:
    """Get payment by ID."""
    row = await fetch_one(
        "SELECT * FROM payments WHERE id = :id",
        {"id": payment_id},
        clinic_id
    )
    return row

async def list_payments_for_patient(
    patient_id: int,
    clinic_id: str = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """List all payments for a patient."""
    rows = await fetch_all(
        """
        SELECT p.*, a.starts_at as appointment_date, d.name as doctor_name
        FROM payments p
        JOIN appointments a ON p.appointment_id = a.id
        JOIN doctors d ON p.doctor_id = d.id
        WHERE p.patient_id = :patient_id
        ORDER BY p.created_at DESC
        LIMIT :limit
        """,
        {"patient_id": patient_id, "limit": limit},
        clinic_id
    )
    return rows

async def update_payment_status(
    payment_id: int,
    status: str,
    transaction_id: str = None,
    clinic_id: str = None
) -> bool:
    """Update payment status."""
    updates = ["status = :status"]
    params = {"id": payment_id, "status": status}
    
    if transaction_id:
        updates.append("transaction_id = :transaction_id")
        params["transaction_id"] = transaction_id
    
    if status == "paid":
        updates.append("paid_at = NOW()")
    
    query = f"UPDATE payments SET {', '.join(updates)} WHERE id = :id"
    result = await execute(query, params, clinic_id)
    return result > 0

async def get_payments_for_appointment(
    appointment_id: int,
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Get all payments for an appointment."""
    rows = await fetch_all(
        "SELECT * FROM payments WHERE appointment_id = :appointment_id",
        {"appointment_id": appointment_id},
        clinic_id
    )
    return rows