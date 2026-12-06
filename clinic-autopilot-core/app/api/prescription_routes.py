"""
Prescription API Routes
"""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id
from app.domain.prescriptions import (
    create_prescription_draft,
    add_medicine_to_draft,
    add_custom_medicine,
    finalize_prescription,
    get_template_list,
    generate_prescription_pdf,
    request_refill,
    approve_refill,
    deny_refill,
    get_pending_refills,
    get_template_list
)
from app.repo.prescriptions import (
    get_prescription,
    list_prescriptions_for_patient,
    list_prescriptions_for_doctor,
    update_prescription_status,
    get_prescriptions_for_appointment,
    check_drug_interactions,
    check_patient_drug_interactions,
    check_allergy_interactions
)
from app.repo.patients import get_patient_by_phone
from app.core.middleware import require_clinic_id
from app.core.middleware import get_current_clinic

router = APIRouter(prefix="/api/prescriptions", tags=["Prescriptions"])


# ==================== PYDANTIC MODELS ====================

class MedicineInput(BaseModel):
    name: str
    strength: str
    dosage_form: str
    dose: str
    frequency: str
    duration: str
    route: str = "PO"
    instructions: str = ""
    quantity: int = 0
    refills_allowed: int = 0
    is_controlled: bool = False
    schedule: str = ""

class PrescriptionDraftRequest(BaseModel):
    patient_phone: str
    doctor_id: int
    medicines: List[MedicineInput]
    notes: str = ""
    appointment_id: Optional[int] = None

class PrescriptionUpdateRequest(BaseModel):
    status: str  # active, completed, cancelled

class RefillRequestCreate(BaseModel):
    prescription_id: int
    patient_phone: str
    pharmacy_id: Optional[int] = None

class RefillActionRequest(BaseModel):
    reason: str = ""

class DrugInteractionCheck(BaseModel):
    drug_names: List[str]

class AllergyCheckRequest(BaseModel):
    patient_phone: str
    drug_names: List[str]


# ==================== PRESCRIPTION CRUD ====================

@router.post("/draft")
async def create_prescription_draft_endpoint(
    request: PrescriptionDraftRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Create a new prescription draft."""
    draft = await create_prescription_draft(
        doctor_id=request.doctor_id,
        patient_phone=request.patient_phone,
        clinic_id=clinic_id
    )
    
    # Add medicines
    for med in request.medicines:
        draft = await add_custom_medicine(
            draft=draft,
            name=med.name,
            strength=med.strength,
            dosage_form=med.dosage_form,
            dose=med.dose,
            frequency=med.frequency,
            duration=med.duration,
            route=med.route,
            instructions=med.instructions,
            quantity=med.quantity,
            refills_allowed=med.refills_allowed,
            is_controlled=med.is_controlled,
            schedule=med.schedule
        )
    
    draft.notes = request.notes
    draft.appointment_id = request.appointment_id
    
    result = await finalize_prescription(draft, clinic_id)
    return result


@router.get("/templates")
async def get_prescription_templates(clinic_id: str = Depends(require_clinic_id)):
    """Get available prescription templates."""
    templates = await get_template_list()
    return {"templates": templates}


@router.post("/draft/add-medicine")
async def add_medicine_to_draft_endpoint(
    draft_data: Dict[str, Any],
    template_key: str,
    customizations: Optional[Dict[str, Any]] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Add a medicine from template to draft."""
    # This would work with a session-based draft system
    # For now, return template info
    from app.domain.prescriptions import PRESCRIPTION_TEMPLATES
    if template_key not in PRESCRIPTION_TEMPLATES:
        raise HTTPException(404, "Template not found")
    
    template = PRESCRIPTION_TEMPLATES[template_key]
    if customizations:
        template = {**template, **customizations}
    
    return {"template": template}


@router.post("/", response_model=Dict[str, Any])
async def create_prescription(
    request: PrescriptionDraftRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Create a complete prescription in one call."""
    draft = await create_prescription_draft(
        doctor_id=request.doctor_id,
        patient_phone=request.patient_phone,
        clinic_id=clinic_id
    )
    
    for med in request.medicines:
        draft = await add_custom_medicine(
            draft=draft,
            name=med.name,
            strength=med.strength,
            dosage_form=med.dosage_form,
            dose=med.dose,
            frequency=med.frequency,
            duration=med.duration,
            route=med.route,
            instructions=med.instructions,
            quantity=med.quantity,
            refills_allowed=med.refills_allowed,
            is_controlled=med.is_controlled,
            schedule=med.schedule
        )
    
    draft.notes = request.notes
    draft.appointment_id = request.appointment_id
    
    result = await finalize_prescription(draft, clinic_id)
    return result


@router.get("/{prescription_id}")
async def get_prescription_endpoint(
    prescription_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get prescription details."""
    prescription = await get_prescription(prescription_id, clinic_id)
    if not prescription:
        raise HTTPException(404, "Prescription not found")
    return prescription


@router.get("/patient/{patient_phone}")
async def get_patient_prescriptions(
    patient_phone: str,
    status: Optional[str] = None,
    limit: int = 50,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get all prescriptions for a patient."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    prescriptions = await list_prescriptions_for_patient(
        patient_id=patient.id,
        clinic_id=clinic_id,
        status=status,
        limit=limit
    )
    return {"prescriptions": prescriptions}


@router.get("/doctor/{doctor_id}")
async def get_doctor_prescriptions(
    doctor_id: int,
    status: Optional[str] = None,
    limit: int = 50,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get prescriptions written by a doctor."""
    prescriptions = await list_prescriptions_for_doctor(
        doctor_id=doctor_id,
        clinic_id=clinic_id,
        status=status,
        limit=limit
    )
    return {"prescriptions": prescriptions}


@router.get("/appointment/{appointment_id}")
async def get_appointment_prescriptions(
    appointment_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get prescriptions for an appointment."""
    prescriptions = await get_prescriptions_for_appointment(appointment_id, clinic_id)
    return {"prescriptions": prescriptions}


@router.patch("/{prescription_id}")
async def update_prescription(
    prescription_id: int,
    request: PrescriptionUpdateRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Update prescription status."""
    success = await update_prescription_status(
        prescription_id=prescription_id,
        status=request.status,
        clinic_id=clinic_id
    )
    if not success:
        raise HTTPException(404, "Prescription not found")
    return {"success": True, "message": f"Status updated to {request.status}"}


@router.get("/{prescription_id}/pdf")
async def get_prescription_pdf(
    prescription_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Generate PDF for prescription."""
    pdf_bytes = await generate_prescription_pdf(prescription_id, clinic_id)
    from fastapi.responses import Response
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=prescription_{prescription_id}.pdf"}
    )


# ==================== DRUG INTERACTIONS ====================

@router.post("/interactions/check")
async def check_interactions(
    request: DrugInteractionCheck,
    clinic_id: str = Depends(require_clinic_id)
):
    """Check drug-drug interactions."""
    interactions = await check_drug_interactions(request.drug_names, clinic_id)
    return {"interactions": interactions}


@router.post("/interactions/patient-check")
async def check_patient_interactions(
    request: AllergyCheckRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Check interactions for a patient's current medications."""
    patient = await get_patient_by_phone(request.patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    interactions = await check_patient_drug_interactions(
        patient.id, request.drug_names, clinic_id
    )
    return {"interactions": interactions}


@router.post("/interactions/allergy-check")
async def check_allergies(
    request: AllergyCheckRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Check for allergy conflicts."""
    patient = await get_patient_by_phone(request.patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    alerts = await check_allergy_interactions(
        patient.id, request.drug_names, clinic_id
    )
    return {"alerts": alerts}


# ==================== REFILL MANAGEMENT ====================

@router.post("/refill/request")
async def request_refill_endpoint(
    request: RefillRequestCreate,
    clinic_id: str = Depends(require_clinic_id)
):
    """Patient requests a refill."""
    result = await request_refill(
        prescription_id=request.prescription_id,
        patient_phone=request.patient_phone,
        pharmacy_id=request.pharmacy_id,
        clinic_id=clinic_id
    )
    return result


@router.get("/refills/pending")
async def get_pending_refills(
    doctor_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get pending refill requests for a doctor."""
    refills = await get_pending_refills(doctor_id, clinic_id)
    return {"refills": refills}


@router.post("/refills/{refill_id}/approve")
async def approve_refill_endpoint(
    refill_id: int,
    request: RefillActionRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Approve a refill request."""
    # Doctor ID would come from auth in production
    doctor_id = 1  # Placeholder
    result = await approve_refill(refill_id, 1, clinic_id)
    return result


@router.post("/refills/{refill_id}/deny")
async def deny_refill_endpoint(
    refill_id: int,
    request: RefillActionRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Deny a refill request."""
    doctor_id = 1  # Placeholder
    result = await deny_refill(refill_id, doctor_id, request.reason, clinic_id)
    return result


@router.get("/doctor/{doctor_id}/refills/pending")
async def get_doctor_pending_refills(
    doctor_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get pending refill requests for a doctor."""
    refills = await get_pending_refills(doctor_id, clinic_id)
    return {"refills": refills}


# ==================== TEMPLATES & UTILITIES ====================

@router.get("/templates")
async def get_prescription_templates_endpoint(
    clinic_id: str = Depends(require_clinic_id)
):
    """Get available prescription templates."""
    templates = await get_template_list()
    return {"templates": templates}


@router.get("/frequencies")
async def get_frequency_options():
    """Get frequency options for prescription writer."""
    return {
        "frequencies": [
            {"code": code, "label": label}
            for code, label in FREQUENCY_MAP.items()
        ]
    }


@router.get("/routes")
async def get_route_options():
    """Get route options for prescription writer."""
    return {
        "routes": [
            {"code": code, "label": label}
            for code, label in ROUTE_MAP.items()
        ]
    }


@router.get("/dosage-forms")
async def get_dosage_forms():
    """Get common dosage forms."""
    return {
        "forms": [
            "tablet", "capsule", "syrup", "suspension", "injection",
            "cream", "ointment", "gel", "drops", "inhaler",
            "patch", "suppository", "sachet", "lozenge", "spray"
        ]
    }