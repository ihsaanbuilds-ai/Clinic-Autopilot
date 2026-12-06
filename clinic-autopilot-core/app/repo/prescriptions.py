"""Prescriptions repository - manages prescriptions, drug interactions, and refills."""
from typing import List, Optional, Dict, Any
from datetime import datetime, date, timedelta
from decimal import Decimal
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id

async def create_prescription(
    appointment_id: int,
    doctor_id: int,
    patient_id: int,
    medicines: List[Dict[str, Any]],
    notes: str = "",
    clinic_id: str = None
) -> Dict[str, Any]:
    """Create a new prescription."""
    prescription_id = await execute_insert(
        """
        INSERT INTO prescriptions 
            (appointment_id, doctor_id, patient_id, medicines, notes, status, created_at, issued_at, expires_at)
        VALUES (:appointment_id, :doctor_id, :patient_id, :medicines, :notes, 'active', NOW(), NOW(), NOW() + INTERVAL '1 year')
        RETURNING id
        """,
        {
            "appointment_id": appointment_id,
            "doctor_id": doctor_id,
            "patient_id": patient_id,
            "medicines": medicines,
            "notes": notes,
        },
        clinic_id
    )
    
    return await get_prescription(prescription_id, clinic_id)

async def get_prescription(prescription_id: int, clinic_id: str = None) -> Optional[Dict[str, Any]]:
    """Get prescription by ID with full details."""
    row = await fetch_one(
        """
        SELECT p.*, d.name as doctor_name, d.specialty as doctor_specialty,
               p.name as patient_name, p.phone as patient_phone
        FROM prescriptions p
        JOIN doctors d ON p.doctor_id = d.id
        JOIN patients p ON p.patient_id = p.id
        WHERE p.id = :id
        """,
        {"id": prescription_id},
        clinic_id
    )
    return row

async def list_prescriptions_for_patient(
    patient_id: int,
    clinic_id: str = None,
    status: Optional[str] = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """List all prescriptions for a patient."""
    query = """
        SELECT pr.*, a.starts_at as appointment_date, d.name as doctor_name, d.specialty as doctor_specialty
        FROM prescriptions pr
        JOIN appointments a ON pr.appointment_id = a.id
        JOIN doctors d ON pr.doctor_id = d.id
        WHERE pr.patient_id = :patient_id
    """
    params = {"patient_id": patient_id, "limit": limit}
    
    if status:
        query += " AND pr.status = :status"
        params["status"] = status
    
    query += " ORDER BY pr.created_at DESC LIMIT :limit"
    
    rows = await fetch_all(query, params, clinic_id)
    return rows

async def list_prescriptions_for_doctor(
    doctor_id: int,
    clinic_id: str = None,
    status: Optional[str] = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """List prescriptions written by a doctor."""
    query = """
        SELECT pr.*, p.name as patient_name, p.phone as patient_phone, a.starts_at as appointment_date
        FROM prescriptions pr
        JOIN patients p ON pr.patient_id = p.id
        JOIN appointments a ON pr.appointment_id = a.id
        WHERE pr.doctor_id = :doctor_id
    """
    params = {"doctor_id": doctor_id, "limit": limit}
    
    if status:
        query += " AND pr.status = :status"
        params["status"] = status
    
    query += " ORDER BY pr.created_at DESC LIMIT :limit"
    
    rows = await fetch_all(query, params, clinic_id)
    return rows

async def update_prescription_status(
    prescription_id: int,
    status: str,
    clinic_id: str = None
) -> bool:
    """Update prescription status (active/completed/cancelled)."""
    result = await execute(
        "UPDATE prescriptions SET status = :status, updated_at = NOW() WHERE id = :id",
        {"id": prescription_id, "status": status},
        clinic_id
    )
    return result > 0

async def get_prescriptions_for_appointment(
    appointment_id: int,
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Get all prescriptions for an appointment."""
    rows = await fetch_all(
        "SELECT * FROM prescriptions WHERE appointment_id = :appointment_id ORDER BY created_at DESC",
        {"appointment_id": appointment_id},
        clinic_id
    )
    return rows


# ==================== DRUG INTERACTIONS ====================

async def check_drug_interactions(
    drug_names: List[str],
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Check for drug-drug interactions among a list of drug names."""
    if len(drug_names) < 2:
        return []
    
    # Get drug IDs
    placeholders = ",".join([f"${i+1}" for i in range(len(drug_names))])
    drug_rows = await fetch_all(
        f"SELECT id, generic_name FROM drugs WHERE generic_name IN ({placeholders})",
        drug_names,
        clinic_id
    )
    
    drug_map = {row["generic_name"].lower(): row["id"] for row in drug_rows}
    drug_ids = list(drug_map.values())
    
    if len(drug_ids) < 2:
        return []
    
    # Find interactions
    placeholders = ",".join([f"${i+1}" for i in range(len(drug_ids))])
    interactions = await fetch_all(
        f"""
        SELECT di.*, d1.generic_name as drug_a, d2.generic_name as drug_b
        FROM drug_interactions di
        JOIN drugs d1 ON di.drug_a_id = d1.id
        JOIN drugs d2 ON di.drug_b_id = d2.id
        WHERE di.drug_a_id IN ({placeholders}) AND di.drug_b_id IN ({placeholders})
        AND di.drug_a_id != di.drug_b_id
        """,
        drug_ids + drug_ids,
        clinic_id
    )
    
    # Filter to only include interactions between prescribed drugs
    prescribed_set = set(d.lower() for d in drug_names)
    results = []
    for inter in interactions:
        if inter["drug_a"].lower() in prescribed_set and inter["drug_b"].lower() in prescribed_set:
            results.append({
                "drug_a": inter["drug_a"],
                "drug_b": inter["drug_b"],
                "severity": inter["severity"],
                "mechanism": inter["mechanism"],
                "clinical_effect": inter["clinical_effect"],
                "management": inter["management"],
                "evidence_level": inter.get("evidence_level", "unknown")
            })
    
    return results


async def check_patient_drug_interactions(
    patient_id: int,
    new_drug_names: List[str],
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Check interactions between new drugs and patient's current medications."""
    from app.repo.prescriptions import list_prescriptions_for_patient
    
    # Get active prescriptions
    active_rx = await list_prescriptions_for_patient(patient_id, clinic_id, status="active")
    
    current_drugs = set()
    for rx in active_rx:
        for med in rx.get("medicines", []):
            current_drugs.add(med["name"].lower())
    
    # Check interactions
    all_drugs = list(current_drugs) + [d.lower() for d in new_drug_names]
    interactions = await check_drug_interactions(all_drugs, clinic_id)
    
    # Filter to only new vs current interactions
    results = []
    for inter in interactions:
        drug_a_lower = inter["drug_a"].lower()
        drug_b_lower = inter["drug_b"].lower()
        
        is_new_a = drug_a_lower in [d.lower() for d in new_drug_names]
        is_new_b = drug_b_lower in [d.lower() for d in new_drug_names]
        is_current_a = drug_a_lower in current_drugs
        is_current_b = drug_b_lower in current_drugs
        
        # Only report new vs current interactions
        if (is_new_a and drug_b_lower in current_drugs) or (is_new_b and drug_a_lower in current_drugs):
            results.append(inter)
    
    return results


async def check_allergy_interactions(
    patient_id: int,
    drug_names: List[str],
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Check if prescribed drugs conflict with patient allergies."""
    from app.repo.patients import get_patient_by_id
    
    patient = await get_patient_by_id(patient_id, clinic_id)
    if not patient or not patient.get("allergies"):
        return []
    
    allergies = [a.strip().lower() for a in patient["allergies"].split(",")]
    alerts = []
    
    for drug in drug_names:
        drug_lower = drug.lower()
        for allergy in allergies:
            if allergy in drug_lower or drug_lower in allergy:
                alerts.append({
                    "drug": drug,
                    "allergy": allergy,
                    "severity": "contraindicated",
                    "message": f"Patient has known allergy to {allergy}"
                })
    
    return alerts