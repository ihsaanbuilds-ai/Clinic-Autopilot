"""
Prescription domain logic - handles prescription creation, validation, and management.
"""
from typing import List, Dict, Any, Optional
from datetime import datetime, date, timedelta
from dataclasses import dataclass

from app.repo.prescriptions import (
    create_prescription, get_prescription, list_prescriptions_for_patient,
    list_prescriptions_for_doctor, update_prescription_status,
    get_prescriptions_for_appointment, check_drug_interactions,
    check_patient_drug_interactions, check_allergy_interactions
)
from app.repo.patients import get_patient_by_phone, get_patient_by_id
from app.repo.doctors import get_doctor, list_doctors
from app.repo.appointments import get_appointment
from app.core.middleware import get_current_clinic, require_clinic_id

# Common prescription templates
PRESCRIPTION_TEMPLATES = {
    "amoxicillin_500": {
        "name": "Amoxicillin",
        "strength": "500mg",
        "dosage_form": "capsule",
        "dose": "500mg",
        "frequency": "TID",
        "duration": "7 days",
        "route": "PO",
        "instructions": "Take with food. Complete the full course.",
        "quantity": 21,
        "refills_allowed": 0,
        "is_controlled": False
    },
    "azithromycin_500": {
        "name": "Azithromycin",
        "strength": "500mg",
        "dosage_form": "tablet",
        "dose": "500mg",
        "frequency": "OD",
        "duration": "3 days",
        "route": "PO",
        "instructions": "Take 1 hour before or 2 hours after meals.",
        "quantity": 3,
        "refills_allowed": 0,
        "is_controlled": False
    },
    "metformin_500": {
        "name": "Metformin",
        "strength": "500mg",
        "dosage_form": "tablet",
        "dose": "500mg",
        "frequency": "BID",
        "duration": "30 days",
        "route": "PO",
        "instructions": "Take with meals. Monitor blood glucose.",
        "quantity": 60,
        "refills_allowed": 5,
        "is_controlled": False
    },
    "amlodipine_5": {
        "name": "Amlodipine",
        "strength": "5mg",
        "dosage_form": "tablet",
        "dose": "5mg",
        "frequency": "OD",
        "duration": "30 days",
        "route": "PO",
        "instructions": "Take in the morning. Monitor blood pressure.",
        "quantity": 30,
        "refills_allowed": 5,
        "is_controlled": False
    },
    "paracetamol_500": {
        "name": "Paracetamol",
        "strength": "500mg",
        "dosage_form": "tablet",
        "dose": "500mg",
        "frequency": "QID",
        "duration": "5 days",
        "route": "PO",
        "instructions": "Take every 6 hours as needed for pain/fever. Max 4g/day.",
        "quantity": 20,
        "refills_allowed": 0,
        "is_controlled": False
    },
    "ibuprofen_400": {
        "name": "Ibuprofen",
        "strength": "400mg",
        "dosage_form": "tablet",
        "dose": "400mg",
        "frequency": "TID",
        "duration": "5 days",
        "route": "PO",
        "instructions": "Take with food. Do not exceed 1200mg/day OTC.",
        "quantity": 15,
        "refills_allowed": 0,
        "is_controlled": False
    },
    "pantoprazole_40": {
        "name": "Pantoprazole",
        "strength": "40mg",
        "dosage_form": "tablet",
        "dose": "40mg",
        "frequency": "OD",
        "duration": "14 days",
        "route": "PO",
        "instructions": "Take 30 minutes before breakfast.",
        "quantity": 14,
        "refills_allowed": 1,
        "is_controlled": False
    },
    "cetirizine_10": {
        "name": "Cetirizine",
        "strength": "10mg",
        "dosage_form": "tablet",
        "dose": "10mg",
        "frequency": "OD",
        "duration": "14 days",
        "route": "PO",
        "instructions": "Take at bedtime. May cause drowsiness.",
        "quantity": 14,
        "refills_allowed": 1,
        "is_controlled": False
    },
    "vitamin_d3_60k": {
        "name": "Vitamin D3",
        "strength": "60,000 IU",
        "dosage_form": "sachet",
        "dose": "60,000 IU",
        "frequency": "Once weekly",
        "duration": "8 weeks",
        "route": "PO",
        "instructions": "Take with milk or after meal.",
        "quantity": 8,
        "refills_allowed": 0,
        "is_controlled": False
    }
}

FREQUENCY_MAP = {
    "OD": "Once daily",
    "BID": "Twice daily",
    "TID": "Three times daily",
    "QID": "Four times daily",
    "HS": "At bedtime",
    "PRN": "As needed",
    "Q6H": "Every 6 hours",
    "Q8H": "Every 8 hours",
    "Q12H": "Every 12 hours",
    "Q6H_PRN": "Every 6 hours as needed",
    "WEEKLY": "Once weekly",
    "BIWEEKLY": "Twice weekly"
}

ROUTE_MAP = {
    "PO": "By mouth",
    "IV": "Intravenous",
    "IM": "Intramuscular",
    "SC": "Subcutaneous",
    "TOP": "Topical",
    "INH": "Inhalation",
    "SL": "Sublingual",
    "PR": "Rectal",
    "OPH": "Ophthalmic",
    "OTIC": "Otic"
}

@dataclass
class PrescriptionDraft:
    """Draft prescription being built."""
    doctor_id: int
    patient_id: int
    appointment_id: Optional[int] = None
    medicines: List[Dict[str, Any]] = None
    notes: str = ""
    status: str = "draft"

    def __post_init__(self):
        if self.medicines is None:
            self.medicines = []


async def create_prescription_draft(
    doctor_id: int,
    patient_phone: str,
    clinic_id: str = None
) -> PrescriptionDraft:
    """Start a new prescription draft."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise ValueError(f"Patient with phone {patient_phone} not found")
    
    return PrescriptionDraft(
        doctor_id=doctor_id,
        patient_id=patient.id
    )


async def add_medicine_to_draft(
    draft: PrescriptionDraft,
    template_key: str,
    customizations: Dict[str, Any] = None
) -> PrescriptionDraft:
    """Add a medicine from template to draft with optional customizations."""
    if template_key not in PRESCRIPTION_TEMPLATES:
        raise ValueError(f"Unknown template: {template_key}")
    
    template = PRESCRIPTION_TEMPLATES[template_key].copy()
    
    if customizations:
        template.update(customizations)
    
    draft.medicines.append(template)
    return draft


async def add_custom_medicine(
    draft: PrescriptionDraft,
    name: str,
    strength: str,
    dosage_form: str,
    dose: str,
    frequency: str,
    duration: str,
    route: str = "PO",
    instructions: str = "",
    quantity: int = 0,
    refills_allowed: int = 0,
    is_controlled: bool = False,
    schedule: str = ""
) -> PrescriptionDraft:
    """Add a custom medicine to draft."""
    medicine = {
        "name": name,
        "strength": strength,
        "dosage_form": dosage_form,
        "dose": dose,
        "frequency": frequency,
        "duration": duration,
        "route": route,
        "instructions": instructions,
        "quantity": quantity,
        "refills_allowed": refills_allowed,
        "is_controlled": is_controlled,
        "schedule": schedule
    }
    draft.medicines.append(medicine)
    return draft


async def finalize_prescription(
    draft: PrescriptionDraft,
    clinic_id: str = None
) -> Dict[str, Any]:
    """Finalize and save prescription."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    if not draft.medicines:
        raise ValueError("Prescription must have at least one medicine")
    
    # Validate each medicine
    for med in draft.medicines:
        if not med.get("name") or not med.get("dose") or not med.get("frequency"):
            raise ValueError("Medicine missing required fields: name, dose, frequency")
    
    # Check for drug interactions
    drug_names = [m["name"] for m in draft.medicines]
    interactions = await check_drug_interactions(drug_names, clinic_id)
    
    # Check patient's current medications for interactions
    from app.repo.prescriptions import check_patient_drug_interactions
    patient_interactions = await check_patient_drug_interactions(
        draft.patient_id, [m["name"] for m in draft.medicines], clinic_id
    )
    
    # Check allergies
    from app.repo.prescriptions import check_allergy_interactions
    patient = await get_patient_by_id(draft.patient_id, clinic_id)
    allergy_alerts = await check_allergy_interactions(
        draft.patient_id, [m["name"] for m in draft.medicines], clinic_id
    )
    
    # Collect all warnings
    warnings = []
    if interactions:
        for inter in interactions:
            if inter["severity"] in ("contraindicated", "major"):
                warnings.append(f"⚠️ {inter['drug_a']} + {inter['drug_b']}: {inter['severity']} interaction")
    
    if patient:
        patient_interactions = [i for i in patient_interactions if i["severity"] in ("contraindicated", "major")]
        if patient_interactions:
            for inter in patient_interactions:
                warnings.append(f"⚠️ {inter['drug_a']} (new) + {inter['drug_b']} (current): {inter['severity']} interaction")
    
    allergy_alerts = await check_allergy_interactions(draft.patient_id, [m["name"] for m in draft.medicines], clinic_id)
    if allergy_alerts:
        for alert in allergy_alerts:
            warnings.append(f"🚨 ALLERGY: {alert['message']}")
    
    # Create prescription
    prescription = await create_prescription(
        appointment_id=draft.appointment_id or 0,
        doctor_id=draft.doctor_id,
        patient_id=draft.patient_id,
        medicines=draft.medicines,
        notes=draft.notes,
        clinic_id=clinic_id
    )
    
    return {
        "prescription": prescription,
        "warnings": warnings,
        "interactions": interactions
    }


async def get_template_list() -> List[Dict[str, Any]]:
    """Get list of available prescription templates."""
    return [
        {
            "key": key,
            "name": value["name"],
            "strength": value["strength"],
            "frequency": value["frequency"],
            "duration": value["duration"],
            "common_use": get_common_use(key)
        }
        for key, value in PRESCRIPTION_TEMPLATES.items()
    ]


def get_common_use(template_key: str) -> str:
    """Get common use description for template."""
    common_uses = {
        "amoxicillin_500": "Bacterial infections (respiratory, dental, skin)",
        "azithromycin_500": "Atypical pneumonia, throat infections",
        "metformin_500": "Type 2 diabetes mellitus",
        "amlodipine_5": "Hypertension, angina",
        "paracetamol_500": "Pain, fever",
        "ibuprofen_400": "Pain, inflammation, fever",
        "pantoprazole_40": "GERD, acid reflux, ulcer prophylaxis",
        "cetirizine_10": "Allergic rhinitis, urticaria",
        "vitamin_d3_60k": "Vitamin D deficiency"
    }
    return common_uses.get(template_key, "General use")


async def generate_prescription_pdf(prescription_id: int, clinic_id: str = None) -> bytes:
    """Generate PDF for prescription."""
    prescription = await get_prescription(prescription_id, clinic_id)
    if not prescription:
        raise ValueError("Prescription not found")
    
    # Get doctor and patient info
    doctor = await get_doctor(prescription["doctor_id"], clinic_id)
    patient = await get_patient_by_id(prescription["patient_id"], clinic_id)
    clinic = get_current_clinic()
    
    # Generate HTML then convert to PDF (using weasyprint or similar)
    html = generate_prescription_html(prescription, doctor, patient, clinic)
    
    # In production, use weasyprint or wkhtmltopdf
    # For now, return HTML
    return html.encode('utf-8')


def generate_prescription_html(
    prescription: Dict,
    doctor: Dict,
    patient: Dict,
    clinic: Any
) -> str:
    """Generate HTML for prescription PDF."""
    medicines_html = ""
    for i, med in enumerate(prescription.get("medicines", []), 1):
        freq_display = FREQUENCY_MAP.get(med.get("frequency", ""), med.get("frequency", ""))
        route_display = ROUTE_MAP.get(med.get("route", ""), med.get("route", ""))
        
        medicines_html += f"""
        <tr>
            <td>{i}</td>
            <td>{med['name']} {med['strength']}</td>
            <td>{med['dosage_form']}</td>
            <td>{med['dose']}</td>
            <td>{freq_display}</td>
            <td>{med['duration']}</td>
            <td>{route_display}</td>
            <td>{med.get('instructions', '')}</td>
            <td>{med.get('quantity', 0)}</td>
        </tr>
        """
    
    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: 'DejaVu Sans', Arial, sans-serif; margin: 20px; }}
            .header {{ display: flex; justify-content: space-between; margin-bottom: 20px; border-bottom: 2px solid #0ea5e9; padding-bottom: 10px; }}
            .clinic-name {{ font-size: 24px; font-weight: bold; color: #0ea5e9; }}
            .rx-label {{ font-size: 18px; color: #666; }}
            .details {{ display: flex; justify-content: space-between; margin: 20px 0; }}
            .detail-box {{ flex: 1; }}
            .label {{ font-size: 12px; color: #666; text-transform: uppercase; }}
            .value {{ font-size: 14px; font-weight: 600; }}
            table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
            th, td {{ border: 1px solid #e2e8f0; padding: 8px; text-align: left; font-size: 12px; }}
            th {{ background: #f1f5f9; font-weight: 600; }}
            .footer {{ margin-top: 30px; display: flex; justify-content: space-between; }}
            .signature {{ border-top: 1px solid #333; width: 200px; text-align: center; padding-top: 5px; }}
            .qr-code {{ width: 80px; height: 80px; }}
        </style>
    </head>
    <body>
        <div class="header">
            <div class="clinic-name">{clinic.name if clinic else 'Clinic'}</div>
            <div class="rx-label">PRESCRIPTION</div>
        </div>
        
        <div class="details">
            <div class="detail-box">
                <div class="label">Patient</div>
                <div class="value">{patient.get('name', '')}</div>
            </div>
            <div class="detail-box">
                <div class="label">Phone</div>
                <div class="value">{patient.get('phone', '')}</div>
            </div>
            <div class="detail-box">
                <div class="label">Date</div>
                <div class="value">{datetime.now().strftime('%d %b %Y')}</div>
            </div>
            <div class="detail-box">
                <div class="label">Doctor</div>
                <div class="value">Dr. {doctor.get('name', '')} ({doctor.get('specialty', '')})</div>
            </div>
        </div>
        
        <table>
            <thead>
                <tr>
                    <th>#</th>
                    <th>Medicine</th>
                    <th>Form</th>
                    <th>Dose</th>
                    <th>Frequency</th>
                    <th>Duration</th>
                    <th>Route</th>
                    <th>Instructions</th>
                    <th>Qty</th>
                </tr>
            </thead>
            <tbody>
                {medicines_html}
            </tbody>
        </table>
        
        <div class="footer">
            <div>
                <div class="signature">Doctor's Signature</div>
                <div style="font-size: 10px; color: #666; margin-top: 5px;">Dr. {doctor.get('name', '')}</div>
            </div>
            <div style="text-align: right;">
                <div class="qr-code" id="qr-code"></div>
                <div style="font-size: 10px; margin-top: 5px;">Scan to verify</div>
            </div>
        </div>
    </body>
    </html>
    """
    return html


# ==================== REFILL MANAGEMENT ====================

async def request_refill(
    prescription_id: int,
    patient_phone: str,
    pharmacy_id: Optional[int] = None,
    clinic_id: str = None
) -> Dict[str, Any]:
    """Patient requests a refill."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise ValueError("Patient not found")
    
    prescription = await get_prescription(prescription_id, clinic_id)
    if not prescription or prescription["patient_id"] != patient.id:
        raise ValueError("Prescription not found or not yours")
    
    if prescription["status"] != "active":
        raise ValueError("Prescription not active")
    
    # Check refills remaining
    # In production, would check refill count from prescription
    
    # Create refill request
    from app.repo.prescriptions import execute_insert
    refill_id = await execute_insert(
        """
        INSERT INTO refill_requests 
            (prescription_id, patient_id, pharmacy_id, status, requested_at)
        VALUES (:prescription_id, :patient_id, :pharmacy_id, 'pending', NOW())
        RETURNING id
        """,
        {
            "prescription_id": prescription_id,
            "patient_id": patient.id,
            "pharmacy_id": pharmacy_id
        },
        clinic_id
    )
    
    # Notify doctor via WhatsApp
    from app.repo.prescriptions import get_prescription
    rx = await get_prescription(prescription_id, clinic_id)
    doctor = await get_doctor(rx["doctor_id"], clinic_id)
    if doctor and doctor.get("phone"):
        from app.channels.whatsapp import send_whatsapp_message
        await send_whatsapp_message(
            doctor["phone"],
            f"🔄 Refill request for {rx['medicines'][0]['name']} from patient. Review in portal.",
            clinic_id=clinic_id
        )
    
    return {"success": True, "refill_id": refill_id, "message": "Refill request sent to doctor"}


async def approve_refill(
    refill_request_id: int,
    doctor_id: int,
    clinic_id: str = None
) -> Dict[str, Any]:
    """Doctor approves refill request."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    # Verify doctor owns the prescription
    from app.repo.base import fetch_one
    refill = await fetch_one(
        """
        SELECT rr.*, p.doctor_id
        FROM refill_requests rr
        JOIN prescriptions p ON rr.prescription_id = p.id
        WHERE rr.id = :id
        """,
        {"id": refill_request_id},
        clinic_id
    )
    
    if not refill or refill["doctor_id"] != doctor_id:
        raise HTTPException(403, "Not authorized")
    
    # Update status
    from app.repo.prescriptions import execute
    await execute(
        "UPDATE refill_requests SET status = 'approved', approved_by = :doctor_id, approved_at = NOW() WHERE id = :id",
        {"id": refill_request_id, "doctor_id": doctor_id},
        clinic_id
    )
    
    # Notify patient
    from app.repo.patients import get_patient_by_id
    patient = await get_patient_by_id(refill["patient_id"], clinic_id)
    if patient:
        from app.channels.whatsapp import send_whatsapp_message
        await send_whatsapp_message(
            patient["phone"],
            f"✅ Your refill request has been approved! The pharmacy will prepare your medication.",
            clinic_id=clinic_id
        )
    
    return {"success": True, "message": "Refill approved"}


async def deny_refill(
    refill_request_id: int,
    doctor_id: int,
    reason: str,
    clinic_id: str = None
) -> Dict[str, Any]:
    """Doctor denies refill request."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    from app.repo.base import fetch_one
    refill = await fetch_one(
        """
        SELECT rr.*, p.doctor_id
        FROM refill_requests rr
        JOIN prescriptions p ON rr.prescription_id = p.id
        WHERE rr.id = :id
        """,
        {"id": refill_request_id},
        clinic_id
    )
    
    if not refill or refill["doctor_id"] != doctor_id:
        raise HTTPException(403, "Not authorized")
    
    from app.repo.prescriptions import execute
    await execute(
        "UPDATE refill_requests SET status = 'denied', approved_by = :doctor_id, approved_at = NOW(), denial_reason = :reason WHERE id = :id",
        {"id": refill_request_id, "doctor_id": doctor_id, "reason": reason},
        clinic_id
    )
    
    # Notify patient
    from app.repo.patients import get_patient_by_id
    patient = await get_patient_by_id(refill["patient_id"], clinic_id)
    if patient:
        from app.channels.whatsapp import send_whatsapp_message
        await send_whatsapp_message(
            patient["phone"],
            f"❌ Your refill request was not approved. Reason: {reason}. Please consult your doctor.",
            clinic_id=clinic_id
        )
    
    return {"success": True, "message": "Refill denied"}


async def get_pending_refills(
    doctor_id: int,
    clinic_id: str = None
) -> List[Dict[str, Any]]:
    """Get pending refill requests for a doctor."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    from app.repo.base import fetch_all
    rows = await fetch_all(
        """
        SELECT rr.*, p.name as patient_name, p.phone as patient_phone,
               pr.medicines, d.name as doctor_name
        FROM refill_requests rr
        JOIN prescriptions p ON rr.prescription_id = p.id
        JOIN patients pt ON rr.patient_id = pt.id
        JOIN doctors d ON p.doctor_id = d.id
        WHERE p.doctor_id = :doctor_id
        AND rr.status = 'pending'
        ORDER BY rr.requested_at DESC
        """,
        {"doctor_id": doctor_id},
        clinic_id
    )
    return rows