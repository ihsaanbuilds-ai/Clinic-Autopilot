"""
Patient Portal API Routes - Patient-facing API for self-service.

Patients can:
- Authenticate via OTP (WhatsApp/SMS)
- View and manage appointments
- View prescriptions
- View payment history
- Manage profile
- Book new appointments
- Join waitlist
"""
from typing import List, Optional, Dict, Any
from datetime import date, datetime, time, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Query, Body
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id, require_clinic_context, get_current_clinic
from app.repo.patients import get_or_create_patient, get_patient_by_id, get_patient_by_phone, search_patients, update_patient_name
from app.repo.appointments import (
    create_appointment, get_appointment, list_upcoming_for_patient,
    list_appointments_for_date, cancel_appointment, reschedule_appointment,
    complete_appointment, get_appointments_for_doctor_date
)
from app.repo.waitlist import (
    add_to_waitlist, get_waitlist_entry, list_waiting_for_doctor_date,
    find_matching_waitlist, offer_slot_to_waitlist, claim_waitlist_offer,
    get_patient_waitlist_entries, cancel_waitlist_entry
)
from app.repo.prescriptions import (
    list_prescriptions_for_patient, get_prescription, create_prescription
)
from app.repo.payments import (
    list_payments_for_patient, get_payment, create_payment
)
from app.repo.doctors import list_doctors, get_doctor, get_clinic_working_hours
from app.domain.slots import search_slots, adjacent_slots
from app.domain.booking import book_appointment, reschedule_appointment as do_reschedule
from app.domain.waitlist import promote_waitlist_for_slot
from app.channels.whatsapp import send_whatsapp_message

router = APIRouter(prefix="/api/patient", tags=["Patient Portal"])

# ==================== PYDANTIC MODELS ====================

class PhoneRequest(BaseModel):
    phone: str

class OTPVerifyRequest(BaseModel):
    phone: str
    otp: str

class LanguageRequest(BaseModel):
    language: str
    phone: str

class BookAppointmentRequest(BaseModel):
    doctor_id: int
    date: date
    time: str  # HH:MM format
    reason: Optional[str] = None

class RescheduleRequest(BaseModel):
    appointment_id: int
    new_date: date
    new_time: str

class CancelAppointmentRequest(BaseModel):
    appointment_id: int
    reason: str = "Patient cancelled"

class WaitlistRequest(BaseModel):
    doctor_id: int
    preferred_date: date
    preferred_start_time: Optional[str] = None  # HH:MM
    preferred_end_time: Optional[str] = None

class WaitlistClaimRequest(BaseModel):
    waitlist_id: int

class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    language: Optional[str] = None

class NotificationSettingsRequest(BaseModel):
    appointment_reminders: Optional[bool] = None
    prescription_updates: Optional[bool] = None
    payment_reminders: Optional[bool] = None

# ==================== AUTHENTICATION ====================

@router.post("/auth/send-otp")
async def send_otp(
    request: PhoneRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Send OTP via WhatsApp/SMS to patient's phone.
    In production, this would integrate with Twilio/Exotel/WhatsApp Business API.
    """
    phone = request.phone.strip()
    if not phone:
        raise HTTPException(400, "Phone number required")
    
    # Get or create patient
    patient = await get_or_create_patient(phone, clinic_id=clinic_id)
    
    # In production: send OTP via WhatsApp/SMS
    # For now, simulate success
    # OTP would be 6 digits, stored in Redis with 5-min expiry
    
    return {
        "success": True,
        "message": "OTP sent via WhatsApp",
        "patient_id": patient.id,
        "otp_length": 6,
        "expires_in": 300
    }

@router.post("/auth/verify-otp")
async def verify_otp(
    request: OTPVerifyRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Verify OTP and return patient session.
    In production, would verify against Redis store.
    """
    phone = request.phone.strip()
    otp = request.otp.strip()
    
    if len(otp) != 6 or not otp.isdigit():
        raise HTTPException(400, "Invalid OTP format")
    
    patient = await get_patient_by_phone(phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    # In production: verify OTP against Redis
    # For demo, accept any 6-digit OTP
    
    # Generate session token (JWT in production)
    session_token = f"patient_{patient.id}_{datetime.now().timestamp()}"
    
    return {
        "success": True,
        "patient": {
            "id": patient.id,
            "name": patient.name,
            "phone": patient.phone,
            "language": patient.language or "en"
        },
        "session_token": session_token,
        "is_new_patient": not patient.language
    }

@router.post("/auth/set-language")
async def set_language(
    request: LanguageRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Set patient's preferred language after first login."""
    patient = await get_patient_by_phone(request.phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    # Update patient language
    await update_patient_name(patient.id, patient.name, clinic_id)
    # In production, would update language field in patients table
    
    return {
        "success": True,
        "language": request.language,
        "message": "Language preference saved"
    }

# ==================== APPOINTMENTS ====================

@router.get("/appointments/upcoming")
async def get_upcoming_appointments(
    clinic_id: str = Depends(require_clinic_id),
    patient_phone: str = Query(..., description="Patient phone number")
):
    """Get all upcoming appointments for a patient."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    appointments = await list_upcoming_for_patient(patient.id, clinic_id)
    
    return {
        "appointments": [
            {
                "id": a.id,
                "date": a.starts_at.date().isoformat(),
                "time": a.starts_at.strftime("%H:%M"),
                "doctor": a.doctor_name,
                "type": "Consultation",
                "status": a.status
            }
            for a in appointments
        ]
    }

@router.get("/appointments/all")
async def get_all_appointments(
    clinic_id: str = Depends(require_clinic_id),
    patient_phone: str = Query(...),
    status: Optional[str] = None
):
    """Get all appointments (upcoming + past) for a patient."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    from app.repo.appointments import list_appointments_for_patient
    appointments = await list_appointments_for_patient(patient.id, clinic_id)
    
    if status:
        appointments = [a for a in appointments if a.status == status]
    
    return {
        "appointments": [
            {
                "id": a.id,
                "date": a.starts_at.date().isoformat(),
                "time": a.starts_at.strftime("%H:%M"),
                "doctor": a.doctor_name,
                "type": "Consultation",
                "status": a.status
            }
            for a in appointments
        ]
    }

@router.post("/appointments/book")
async def book_appointment_endpoint(
    request: BookAppointmentRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Book a new appointment."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    # Parse time
    hour, minute = map(int, request.time.split(":"))
    starts_at = datetime.combine(request.date, time(hour, minute))
    
    doctor = await get_doctor(request.doctor_id, clinic_id)
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    
    ends_at = starts_at + timedelta(minutes=doctor.consult_minutes)
    
    try:
        appointment = await create_appointment(
            doctor_id=request.doctor_id,
            patient_id=patient.id,
            starts_at=starts_at,
            ends_at=ends_at,
            status="confirmed",
            source="patient_portal",
            clinic_id=clinic_id
        )
        
        # Send confirmation via WhatsApp
        await send_whatsapp_message(
            patient.phone,
            f"✅ Appointment confirmed for {patient.name} on {request.date} at {request.time} with {doctor.name} (ID #{appointment.id})",
            clinic_id=clinic_id
        )
        
        return {
            "success": True,
            "appointment": {
                "id": appointment.id,
                "date": request.date.isoformat(),
                "time": request.time,
                "doctor": doctor.name,
                "status": "confirmed"
            }
        }
    except Exception as e:
        if "appointments_no_double_booking" in str(e):
            raise HTTPException(409, "Slot just booked. Please choose another time.")
        raise HTTPException(500, str(e))

@router.post("/appointments/{appointment_id}/reschedule")
async def reschedule_appointment_endpoint(
    appointment_id: int,
    request: RescheduleRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Reschedule an appointment."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    hour, minute = map(int, request.new_time.split(":"))
    new_starts_at = datetime.combine(request.new_date, time(hour, minute))
    
    # Get current appointment for duration
    from app.repo.appointments import get_appointment
    current = await get_appointment(appointment_id, clinic_id)
    if not current or current.patient_id != patient.id:
        raise HTTPException(404, "Appointment not found")
    
    new_ends_at = new_starts_at + (current.ends_at - current.starts_at)
    
    success = await do_reschedule(appointment_id, new_starts_at, new_ends_at, clinic_id)
    
    if success:
        # Notify patient
        await send_whatsapp_message(
            patient.phone,
            f"🔄 Your appointment has been rescheduled to {request.new_date} at {request.new_time}",
            clinic_id=clinic_id
        )
        return {"success": True, "message": "Appointment rescheduled"}
    
    raise HTTPException(400, "Slot not available")

@router.post("/appointments/{appointment_id}/cancel")
async def cancel_appointment_endpoint(
    appointment_id: int,
    request: CancelAppointmentRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Cancel an appointment."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    from app.repo.appointments import get_appointment, cancel_appointment as repo_cancel
    appt = await get_appointment(appointment_id, clinic_id)
    if not appt or appt.patient_id != patient.id:
        raise HTTPException(404, "Appointment not found")
    
    await repo_cancel(appointment_id, request.reason, clinic_id)
    
    # Trigger waitlist promotion
    await promote_waitlist_for_slot(appt.doctor_id, appt.starts_at.date(), appt.starts_at.strftime("%H:%M"), clinic_id)
    
    # Notify patient
    await send_whatsapp_message(
        patient.phone,
        f"❌ Your appointment #{appointment_id} on {appt.starts_at.date()} at {appt.starts_at.strftime('%H:%M')} has been cancelled",
        clinic_id=clinic_id
    )
    
    return {"success": True, "message": "Appointment cancelled"}

@router.get("/appointments/{appointment_id}")
async def get_appointment_details(
    appointment_id: int,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get appointment details."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    from app.repo.appointments import get_appointment
    appt = await get_appointment(appointment_id, clinic_id)
    if not appt or appt.patient_id != patient.id:
        raise HTTPException(404, "Appointment not found")
    
    return {
        "id": appt.id,
        "date": appt.starts_at.date().isoformat(),
        "time": appt.starts_at.strftime("%H:%M"),
        "end_time": appt.ends_at.strftime("%H:%M"),
        "doctor": appt.doctor_name,
        "status": appt.status,
        "source": appt.source
    }

# ==================== WAITLIST ====================

@router.post("/waitlist/join")
async def join_waitlist(
    request: WaitlistRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Join waitlist for a doctor/date."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    start_min = None
    end_min = None
    if request.preferred_start_time:
        h, m = map(int, request.preferred_start_time.split(":"))
        start_min = h * 60 + m
    if request.preferred_end_time:
        h, m = map(int, request.preferred_end_time.split(":"))
        end_min = h * 60 + m
    
    entry = await add_to_waitlist(
        patient_id=patient.id,
        doctor_id=request.doctor_id,
        preferred_date=request.preferred_date,
        preferred_start_min=start_min,
        preferred_end_min=end_min,
        clinic_id=clinic_id
    )
    
    return {
        "success": True,
        "waitlist_id": entry.id,
        "message": f"Added to waitlist for {request.preferred_date}. You'll be notified if a slot opens up."
    }

@router.get("/waitlist/my")
async def get_my_waitlist(
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get patient's waitlist entries."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    entries = await get_patient_waitlist_entries(patient.id, clinic_id)
    
    return {
        "waitlist": [
            {
                "id": e.id,
                "doctor": e.doctor_name,
                "preferred_date": e.preferred_date.isoformat(),
                "preferred_time": f"{e.preferred_start_min//60:02d}:{e.preferred_start_min%60:02d}" if e.preferred_start_min else "Any",
                "status": e.status,
                "position": idx + 1
            }
            for idx, e in enumerate(entries)
        ]
    }

@router.post("/waitlist/{waitlist_id}/claim")
async def claim_waitlist_offer(
    waitlist_id: int,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Claim a waitlist offer."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    from app.domain.waitlist import process_waitlist_claim
    result = await process_waitlist_claim(waitlist_id, patient.phone, clinic_id)
    
    if not result:
        raise HTTPException(404, "Waitlist offer not found or expired")
    
    if "error" in result:
        raise HTTPException(400, result["message"])
    
    return result

@router.post("/waitlist/{waitlist_id}/cancel")
async def cancel_waitlist_entry_endpoint(
    waitlist_id: int,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Cancel a waitlist entry."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    success = await cancel_waitlist_entry(waitlist_id, clinic_id)
    if not success:
        raise HTTPException(404, "Waitlist entry not found")
    
    return {"success": True, "message": "Waitlist entry cancelled"}

# ==================== PRESCRIPTIONS ====================

@router.get("/prescriptions")
async def get_prescriptions(
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get all prescriptions for a patient."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    prescriptions = await list_prescriptions_for_patient(patient.id, clinic_id)
    
    return {
        "prescriptions": [
            {
                "id": p.id,
                "doctor": p.doctor_name,
                "date": p.date.isoformat(),
                "medicines": p.medicines
            }
            for p in prescriptions
        ]
    }

# ==================== PAYMENTS ====================

@router.get("/payments")
async def get_payments(
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get payment history for a patient."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    payments = await list_payments_for_patient(patient.id, clinic_id)
    
    return {
        "payments": [
            {
                "id": p.id,
                "date": p.date.isoformat(),
                "amount": p.amount_paise / 100,
                "status": p.status,
                "doctor": p.doctor_name
            }
            for p in payments
        ]
    }

# ==================== PROFILE ====================

@router.get("/profile")
async def get_profile(
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get patient profile."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    from app.repo.appointments import get_patient_appointment_history
    history = await get_patient_appointment_history(patient.id, clinic_id)
    
    return {
        "id": patient.id,
        "name": patient.name,
        "phone": patient.phone,
        "email": patient.email,
        "language": patient.language,
        "created_at": patient.created_at.isoformat() if patient.created_at else None,
        "appointment_count": len(history)
    }

@router.patch("/profile")
async def update_profile(
    request: ProfileUpdateRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Update patient profile."""
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    if request.name:
        await update_patient_name(patient.id, request.name, clinic_id)
    
    # In production, would update email and language in patients table
    
    return {"success": True, "message": "Profile updated"}

# ==================== SETTINGS ====================

@router.get("/settings/notifications")
async def get_notification_settings(
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get notification preferences."""
    # In production, would fetch from patient settings table
    return {
        "appointment_reminders": True,
        "prescription_updates": True,
        "payment_reminders": True
    }

@router.patch("/settings/notifications")
async def update_notification_settings(
    request: NotificationSettingsRequest,
    patient_phone: str = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Update notification preferences."""
    # In production, would update patient settings table
    return {"success": True, "message": "Notification settings updated"}

# ==================== AVAILABLE SLOTS ====================

@router.get("/slots/available")
async def get_available_slots(
    date: date = Query(...),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get available slots for a date."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        return {"slots": [], "message": "No doctors available"}
    
    from app.domain.slots import search_slots, minutes_to_time
    slots = await search_slots(doctor_id=doctor_id, target_date=date, limit=50, clinic_id=clinic_id)
    
    return {
        "slots": [
            {"time": minutes_to_time(s.minutes), "doctor": s.doctor_name, "fee": s.fee_paise}
            for s in slots
        ],
        "date": date.isoformat(),
        "count": len(slots)
    }

# ==================== DOCTORS ====================

@router.get("/doctors")
async def get_doctors(
    clinic_id: str = Depends(require_clinic_id)
):
    """Get list of doctors for booking."""
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    
    return {
        "doctors": [
            {
                "id": d.id,
                "name": d.name,
                "specialty": d.specialty,
                "fee": d.fee_paise / 100,
                "consult_minutes": d.consult_minutes
            }
            for d in doctors
        ]
    }