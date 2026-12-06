"""API routes for the clinic-core service."""
from typing import List, Optional
from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Request, Query, Response
from pydantic import BaseModel
import logging

from app.core.middleware import require_clinic_id, require_clinic_context
from app.core.middleware import get_current_clinic

logger = logging.getLogger(__name__)
from app.repo.doctors import (
    list_doctors, get_doctor, create_doctor, update_doctor,
    get_doctor_hours, set_doctor_hours, add_doctor_leave, get_doctor_leaves,
    is_doctor_on_leave, get_clinic_working_hours
)
from app.repo.patients import (
    get_or_create_patient, get_patient_by_id, get_patient_by_phone,
    search_patients, get_patient_appointment_history
)
from app.repo.appointments import (
    create_appointment, get_appointment, update_appointment_status,
    cancel_appointment, complete_appointment, mark_no_show, reschedule_appointment,
    list_upcoming_for_patient, list_appointments_for_date,
    get_todays_appointments, get_week_appointments,
    sweep_completed_appointments, list_awaiting_followup
)
from app.repo.waitlist import (
    add_to_waitlist, get_waitlist_entry, list_waiting_for_doctor_date,
    find_matching_waitlist, offer_slot_to_waitlist, claim_waitlist_offer,
    expire_waitlist_offer, get_expired_offers, cancel_waitlist_entry,
    set_waitlist_status, get_patient_waitlist_entries
)
from app.repo.escalations import (
    create_escalation, get_pending_escalations, acknowledge_escalation,
    resolve_escalation, is_patient_escalated, log_emergency_escalation
)
from app.repo.conversations import get_conversation_state, clear_conversation
from app.repo.settings import (
    get_setting, set_setting, get_all_settings, get_license_info,
    update_license, check_license_valid, get_blocked_dates,
    block_date, unblock_date, is_date_blocked
)
from app.repo.reviews import get_review_stats
from app.domain.booking import book_appointment, reschedule_appointment as do_reschedule
from app.domain.waitlist import promote_waitlist_for_slot
from app.domain.reminders import dispatch_24h_reminders, dispatch_2h_reminders
from app.domain.followup import dispatch_followups
from app.channels.whatsapp import send_whatsapp_message, handle_whatsapp_webhook
from app.channels.voice import process_call
from app.channels.exotel import (
    handle_exotel_voice_webhook as handle_exotel_voice_webhook_v2,
    handle_exotel_whatsapp_webhook,
    get_unified_webhook_urls,
    configure_exotel_number,
    make_outbound_call,
    send_exotel_whatsapp
)

router = APIRouter()

# ============================================================
# HEALTH & INFO
# ============================================================

@router.get("/health")
async def health():
    return {"status": "healthy"}

@router.get("/info")
async def clinic_info(clinic_id: str = Depends(require_clinic_id)):
    config = get_current_clinic()
    return {
        "clinic_id": clinic_id,
        "name": config.name,
        "timezone": config.timezone,
        "license_plan": config.license_plan,
        "license_status": config.license_status,
    }

# ============================================================
# DOCTORS
# ============================================================

class DoctorCreate(BaseModel):
    name: str
    specialty: str
    fee_paise: int
    consult_minutes: int = 15
    phone: Optional[str] = None

class DoctorHoursItem(BaseModel):
    weekday: int  # 0=Sunday
    start_time: str  # HH:MM
    end_time: str    # HH:MM
    closed: bool = False

@router.get("/doctors")
async def api_list_doctors(active_only: bool = True, clinic_id: str = Depends(require_clinic_id)):
    doctors = await list_doctors(active_only, clinic_id)
    return {"doctors": doctors}

@router.get("/doctors/{doctor_id}")
async def api_get_doctor(doctor_id: int, clinic_id: str = Depends(require_clinic_id)):
    doctor = await get_doctor(doctor_id, clinic_id)
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    return doctor

@router.post("/doctors")
async def api_create_doctor(data: DoctorCreate, clinic_id: str = Depends(require_clinic_id)):
    doctor = await create_doctor(
        data.name, data.specialty, data.fee_paise,
        data.consult_minutes, data.phone, clinic_id
    )
    return doctor

@router.patch("/doctors/{doctor_id}")
async def api_update_doctor(doctor_id: int, data: dict, clinic_id: str = Depends(require_clinic_id)):
    doctor = await update_doctor(doctor_id, data, clinic_id)
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    return doctor

@router.get("/doctors/{doctor_id}/hours")
async def api_get_doctor_hours(doctor_id: int, clinic_id: str = Depends(require_clinic_id)):
    hours = await get_doctor_hours(doctor_id, clinic_id)
    return {"hours": hours}

@router.put("/doctors/{doctor_id}/hours")
async def api_set_doctor_hours(doctor_id: int, hours: List[DoctorHoursItem], clinic_id: str = Depends(require_clinic_id)):
    hours_data = [h.dict() for h in hours]
    result = await set_doctor_hours(doctor_id, hours_data, clinic_id)
    return {"hours": result}

@router.post("/doctors/{doctor_id}/leaves")
async def api_add_leave(
    doctor_id: int,
    start_date: date,
    end_date: date,
    reason: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    leave = await add_doctor_leave(doctor_id, start_date, end_date, reason, clinic_id)
    return leave

@router.get("/doctors/{doctor_id}/leaves")
async def api_get_leaves(doctor_id: int, clinic_id: str = Depends(require_clinic_id)):
    leaves = await get_doctor_leaves(doctor_id, clinic_id)
    return {"leaves": leaves}

@router.get("/working-hours")
async def api_get_working_hours(clinic_id: str = Depends(require_clinic_id)):
    hours = await get_clinic_working_hours(clinic_id)
    return {"working_hours": {str(k): {"open": v.open.isoformat(), "close": v.close.isoformat(), "closed": v.closed} for k, v in hours.items()}}

# ============================================================
# PATIENTS
# ============================================================

class PatientSearch(BaseModel):
    query: str
    limit: int = 20

@router.get("/patients/search")
async def api_search_patients(q: str, limit: int = 20, clinic_id: str = Depends(require_clinic_id)):
    patients = await search_patients(q, limit, clinic_id)
    return {"patients": patients}

@router.get("/patients/phone/{phone}")
async def api_get_patient_by_phone(phone: str, clinic_id: str = Depends(require_clinic_id)):
    patient = await get_patient_by_phone(phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    return patient

@router.get("/patients/{patient_id}")
async def api_get_patient(patient_id: int, clinic_id: str = Depends(require_clinic_id)):
    patient = await get_patient_by_id(patient_id, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    return patient

@router.get("/patients/{patient_id}/history")
async def api_patient_history(patient_id: int, clinic_id: str = Depends(require_clinic_id)):
    history = await get_patient_appointment_history(patient_id, clinic_id)
    return {"appointments": history}

# ============================================================
# APPOINTMENTS
# ============================================================

class AppointmentCreate(BaseModel):
    doctor_id: int
    patient_phone: str
    patient_name: str
    date: date
    time: str  # HH:MM
    source: str = "admin"

@router.get("/appointments/today")
async def api_todays_appointments(clinic_id: str = Depends(require_clinic_id)):
    appointments = await get_todays_appointments(clinic_id)
    return {"appointments": appointments}

@router.get("/appointments/week")
async def api_week_appointments(clinic_id: str = Depends(require_clinic_id)):
    appointments = await get_week_appointments(clinic_id)
    return {"appointments": appointments}

@router.get("/appointments/date/{target_date}")
async def api_appointments_for_date(target_date: date, doctor_id: Optional[int] = None, clinic_id: str = Depends(require_clinic_id)):
    appointments = await list_appointments_for_date(target_date, doctor_id, clinic_id)
    return {"appointments": appointments}

@router.get("/appointments/patient/{patient_phone}")
async def api_patient_appointments(patient_phone: str, clinic_id: str = Depends(require_clinic_id)):
    appointments = await list_upcoming_for_patient(
        (await get_or_create_patient(patient_phone, clinic_id=clinic_id)).id,
        clinic_id
    )
    return {"appointments": appointments}

@router.post("/appointments")
async def api_create_appointment(data: AppointmentCreate, clinic_id: str = Depends(require_clinic_id)):
    # Parse time
    hour, minute = map(int, data.time.split(":"))
    from datetime import datetime, timedelta
    starts_at = datetime.combine(data.date, datetime.min.time()).replace(hour=hour, minute=minute)
    
    doctor = await get_doctor(data.doctor_id, clinic_id)
    ends_at = starts_at + timedelta(minutes=doctor.consult_minutes if doctor else 15)
    
    patient = await get_or_create_patient(data.patient_phone, data.patient_name, clinic_id)
    
    appointment = await create_appointment(
        doctor_id=data.doctor_id,
        patient_id=patient.id,
        starts_at=starts_at,
        ends_at=ends_at,
        source=data.source,
        clinic_id=clinic_id
    )
    return appointment

@router.get("/appointments/{appointment_id}")
async def api_get_appointment(appointment_id: int, clinic_id: str = Depends(require_clinic_id)):
    appointment = await get_appointment(appointment_id, clinic_id)
    if not appointment:
        raise HTTPException(404, "Appointment not found")
    return appointment

@router.patch("/appointments/{appointment_id}/status")
async def api_update_status(
    appointment_id: int,
    status: str,
    cancel_reason: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    from app.domain.models import AppointmentStatus
    try:
        status_enum = AppointmentStatus(status)
    except ValueError:
        raise HTTPException(400, f"Invalid status: {status}")
    
    success = await update_appointment_status(appointment_id, status_enum, cancel_reason, clinic_id)
    if not success:
        raise HTTPException(404, "Appointment not found")
    return {"success": True}

@router.post("/appointments/{appointment_id}/cancel")
async def api_cancel_appointment(appointment_id: int, reason: str = "admin", clinic_id: str = Depends(require_clinic_id)):
    success = await cancel_appointment(appointment_id, reason, clinic_id)
    if not success:
        raise HTTPException(404, "Appointment not found")
    return {"success": True}

@router.post("/appointments/{appointment_id}/complete")
async def api_complete_appointment(appointment_id: int, clinic_id: str = Depends(require_clinic_id)):
    success = await complete_appointment(appointment_id, clinic_id)
    if not success:
        raise HTTPException(404, "Appointment not found")
    return {"success": True}

@router.post("/appointments/{appointment_id}/no-show")
async def api_no_show(appointment_id: int, clinic_id: str = Depends(require_clinic_id)):
    success = await mark_no_show(appointment_id, clinic_id)
    if not success:
        raise HTTPException(404, "Appointment not found")
    return {"success": True}

@router.post("/appointments/{appointment_id}/reschedule")
async def api_reschedule(
    appointment_id: int,
    new_date: date,
    new_time: str,
    clinic_id: str = Depends(require_clinic_id)
):
    hour, minute = map(int, new_time.split(":"))
    from datetime import datetime, timedelta
    new_starts_at = datetime.combine(new_date, datetime.min.time()).replace(hour=hour, minute=minute)
    
    # Get current appointment for duration
    current = await get_appointment(appointment_id, clinic_id)
    if not current:
        raise HTTPException(404, "Appointment not found")
    
    new_ends_at = new_starts_at + (current.ends_at - current.starts_at)
    
    success = await reschedule_appointment(appointment_id, new_starts_at, new_ends_at, clinic_id)
    if not success:
        raise HTTPException(400, "Slot not available")
    return {"success": True}

# ============================================================
# WAITLIST
# ============================================================

class WaitlistCreate(BaseModel):
    patient_phone: str
    patient_name: Optional[str] = None
    doctor_id: int
    preferred_date: date
    preferred_start_min: Optional[int] = None
    preferred_end_min: Optional[int] = None

@router.post("/waitlist")
async def api_add_waitlist(data: WaitlistCreate, clinic_id: str = Depends(require_clinic_id)):
    patient = await get_or_create_patient(data.patient_phone, data.patient_name, clinic_id)
    entry = await add_to_waitlist(
        patient.id, data.doctor_id, data.preferred_date,
        data.preferred_start_min, data.preferred_end_min, clinic_id
    )
    return entry

@router.get("/waitlist/doctor/{doctor_id}/date/{target_date}")
async def api_doctor_waitlist(doctor_id: int, target_date: date, clinic_id: str = Depends(require_clinic_id)):
    entries = await list_waiting_for_doctor_date(doctor_id, target_date, clinic_id=clinic_id)
    return {"waitlist": entries}

@router.get("/waitlist/patient/{patient_phone}")
async def api_patient_waitlist(patient_phone: str, clinic_id: str = Depends(require_clinic_id)):
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        return {"waitlist": []}
    entries = await get_patient_waitlist_entries(patient.id, clinic_id)
    return {"waitlist": entries}

@router.post("/waitlist/{waitlist_id}/offer")
async def api_offer_slot(
    waitlist_id: int,
    offered_for: datetime,
    ttl_minutes: int = 30,
    clinic_id: str = Depends(require_clinic_id)
):
    success = await offer_slot_to_waitlist(waitlist_id, offered_for, ttl_minutes, clinic_id)
    return {"success": success}

@router.post("/waitlist/{waitlist_id}/claim")
async def api_claim_waitlist(waitlist_id: int, clinic_id: str = Depends(require_clinic_id)):
    # This would be called by patient via WhatsApp
    # Need patient phone from context
    raise HTTPException(501, "Use WhatsApp to claim waitlist offers")

@router.post("/waitlist/{waitlist_id}/cancel")
async def api_cancel_waitlist(waitlist_id: int, clinic_id: str = Depends(require_clinic_id)):
    success = await cancel_waitlist_entry(waitlist_id, clinic_id)
    return {"success": success}

# ============================================================
# ESCALATIONS
# ============================================================

@router.get("/escalations")
async def api_pending_escalations(clinic_id: str = Depends(require_clinic_id)):
    escalations = await get_pending_escalations(clinic_id)
    return {"escalations": escalations}

@router.post("/escalations/{escalation_id}/acknowledge")
async def api_acknowledge_escalation(escalation_id: int, clinic_id: str = Depends(require_clinic_id)):
    success = await acknowledge_escalation(escalation_id, clinic_id)
    return {"success": success}

@router.post("/escalations/{escalation_id}/resolve")
async def api_resolve_escalation(escalation_id: int, clinic_id: str = Depends(require_clinic_id)):
    success = await resolve_escalation(escalation_id, clinic_id)
    return {"success": success}

@router.post("/escalations/phone/{phone}/resolve")
async def api_resolve_by_phone(phone: str, clinic_id: str = Depends(require_clinic_id)):
    success = await resolve_escalation_by_phone(phone, clinic_id)
    return {"success": success}

# ============================================================
# SETTINGS & LICENSE
# ============================================================

class SettingUpdate(BaseModel):
    key: str
    value: dict

@router.get("/settings")
async def api_get_settings(clinic_id: str = Depends(require_clinic_id)):
    settings = await get_all_settings(clinic_id)
    return {"settings": settings}

@router.get("/settings/{key}")
async def api_get_setting(key: str, clinic_id: str = Depends(require_clinic_id)):
    value = await get_setting(key, clinic_id)
    return {"key": key, "value": value}

@router.put("/settings/{key}")
async def api_set_setting(key: str, data: SettingUpdate, clinic_id: str = Depends(require_clinic_id)):
    success = await set_setting(key, data.value, clinic_id)
    return {"success": success}

@router.get("/license")
async def api_get_license(clinic_id: str = Depends(require_clinic_id)):
    license_info = await get_license_info(clinic_id)
    valid = await check_license_valid(clinic_id)
    return {"license": license_info, "valid": valid}

@router.post("/license/update")
async def api_update_license(
    plan: Optional[str] = None,
    status: Optional[str] = None,
    expires_at: Optional[str] = None,
    grace_until: Optional[str] = None,
    razorpay_subscription_id: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    success = await update_license(
        plan, status, expires_at, grace_until, razorpay_subscription_id, clinic_id
    )
    return {"success": success}

@router.get("/blocked-dates")
async def api_blocked_dates(doctor_id: Optional[int] = None, clinic_id: str = Depends(require_clinic_id)):
    dates = await get_blocked_dates(doctor_id, clinic_id)
    return {"blocked_dates": dates}

@router.post("/blocked-dates")
async def api_block_date(
    doctor_id: int,
    blocked_date: date,
    reason: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    success = await block_date(doctor_id, blocked_date, reason, clinic_id)
    return {"success": success}

@router.delete("/blocked-dates")
async def api_unblock_date(
    doctor_id: int,
    blocked_date: date,
    clinic_id: str = Depends(require_clinic_id)
):
    success = await unblock_date(doctor_id, blocked_date, clinic_id)
    return {"success": success}

# ============================================================
# SCHEDULER JOBS (Manual triggers)
# ============================================================

@router.post("/scheduler/reminders/24h")
async def api_trigger_24h_reminders(clinic_id: str = Depends(require_clinic_id)):
    result = await dispatch_24h_reminders(clinic_id)
    return result

@router.post("/scheduler/reminders/2h")
async def api_trigger_2h_reminders(clinic_id: str = Depends(require_clinic_id)):
    result = await dispatch_2h_reminders(clinic_id)
    return result

@router.post("/scheduler/followups")
async def api_trigger_followups(days_ago: int = 2, clinic_id: str = Depends(require_clinic_id)):
    result = await dispatch_followups(days_ago, clinic_id)
    return result

@router.post("/scheduler/sweep-completed")
async def api_sweep_completed(clinic_id: str = Depends(require_clinic_id)):
    ids = await sweep_completed_appointments(clinic_id)
    return {"completed": len(ids), "appointment_ids": ids}

# ============================================================
# WEBHOOKS
# ============================================================

@router.post("/webhook/whatsapp")
async def api_whatsapp_webhook(request: Request, clinic_id: str = Depends(require_clinic_id)):
    payload = await request.json()
    result = await handle_whatsapp_webhook(payload, clinic_id)
    return result

@router.post("/webhook/voice")
async def api_voice_webhook(request: Request, clinic_id: str = Depends(require_clinic_id)):
    payload = await request.json()
    result = await handle_exotel_voice_webhook(payload, clinic_id)
    return result

@router.post("/voice/process-call")
async def api_process_voice_call(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Process voice call turn (for testing)."""
    data = await request.json()
    result = await process_call(
        clinic_id,
        data.get("text", ""),
        data.get("phone", ""),
        data.get("language_code", "en-IN")
    )
    return result

# ============================================================
# EXOTEL UNIFIED WEBHOOKS (Voice + WhatsApp on same number)
# ============================================================

@router.post("/exotel/voice/{clinic_id}/webhook")
async def api_exotel_voice_webhook(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Exotel Voice Webhook - Handles incoming calls, DTMF, speech, recordings.
    Expects form-encoded data from Exotel.
    """
    from fastapi import Response
    result = await handle_exotel_voice_webhook_v2(request, clinic_id)
    
    if "exoml" in result:
        return Response(
            content=result["exoml"],
            media_type=result.get("content_type", "application/xml")
        )
    return result


@router.post("/exotel/voice/{clinic_id}/process")
async def api_exotel_voice_process(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Exotel Voice Process - Handles DTMF and speech input after <Gather>.
    Expects form-encoded data from Exotel.
    """
    from fastapi import Response
    result = await handle_exotel_voice_webhook_v2(request, clinic_id)
    
    if "exoml" in result:
        return Response(
            content=result["exoml"],
            media_type=result.get("content_type", "application/xml")
        )
    return result


@router.post("/exotel/whatsapp/{clinic_id}/webhook")
async def api_exotel_whatsapp_webhook(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Exotel WhatsApp Business API Webhook.
    Expects JSON payload from Exotel.
    """
    result = await handle_exotel_whatsapp_webhook(request, clinic_id)
    return result


@router.post("/exotel/status/{clinic_id}")
async def api_exotel_status_callback(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Exotel Call Status Callback.
    Receives call status updates (ringing, answered, completed, failed).
    """
    form = await request.form()
    data = dict(form)
    
    call_sid = data.get("CallSid", "")
    status = data.get("CallStatus", "")
    duration = data.get("Duration", "0")
    
    logger.info(f"Exotel status callback: {call_sid} - {status} ({duration}s)")
    
    # Log call status to database
    # Could save to call_logs table
    
    return {"status": "received"}


@router.get("/exotel/webhook-urls")
async def api_exotel_webhook_urls(clinic_id: str = Depends(require_clinic_id)):
    """Get webhook URLs for Exotel configuration."""
    from app.core.middleware import get_current_clinic
    config = get_current_clinic()
    base_url = f"https://{config.clinic_slug}.yourdomain.com"  # Should be configurable
    urls = get_unified_webhook_urls(clinic_id, base_url)
    return {"webhook_urls": urls}


@router.post("/exotel/configure")
async def api_configure_exotel(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Configure Exotel number with webhooks (run during provisioning)."""
    data = await request.json()
    result = await configure_exotel_number(
        clinic_id=clinic_id,
        exotel_sid=data.get("exotel_sid"),
        api_key=data.get("api_key"),
        api_token=data.get("api_token"),
        virtual_number=data.get("virtual_number")
    )
    return result


@router.post("/exotel/outbound-call")
async def api_exotel_outbound_call(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Make an outbound call via Exotel."""
    data = await request.json()
    result = await make_outbound_call(
        clinic_id=clinic_id,
        to_number=data.get("to_number"),
        message=data.get("message"),
        caller_id=data.get("caller_id")
    )
    return result


@router.post("/exotel/whatsapp/send")
async def api_exotel_whatsapp_send(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Send WhatsApp message via Exotel Business API."""
    data = await request.json()
    result = await send_exotel_whatsapp(
        clinic_id=clinic_id,
        to_number=data.get("to_number"),
        message=data.get("message"),
        template_name=data.get("template_name"),
        template_params=data.get("template_params")
    )
    return result

# ============================================================
# CONVERSATIONS
# ============================================================

@router.get("/conversations/{phone}")
async def api_get_conversation(phone: str, clinic_id: str = Depends(require_clinic_id)):
    state = await get_conversation_state(phone, clinic_id)
    return {"phone": phone, "state": state}

@router.delete("/conversations/{phone}")
async def api_clear_conversation(phone: str, clinic_id: str = Depends(require_clinic_id)):
    success = await clear_conversation(phone, clinic_id)
    return {"success": success}

# ============================================================
# ANALYTICS
# ============================================================

@router.get("/analytics/reviews")
async def api_review_stats(clinic_id: str = Depends(require_clinic_id)):
    stats = await get_review_stats(clinic_id)
    return stats

@router.get("/analytics/summary")
async def api_analytics_summary(
    target_date: Optional[date] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    if target_date is None:
        target_date = date.today()
    
    from app.repo.appointments import get_appointment_stats
    from app.repo.waitlist import get_waitlist_stats
    from app.repo.escalations import get_escalation_stats
    
    appt_stats = await get_appointment_stats(target_date, clinic_id)
    waitlist_stats = await get_waitlist_stats(target_date, clinic_id)
    escalation_stats = await get_escalation_stats(clinic_id)
    
    return {
        "date": target_date.isoformat(),
        "appointments": appt_stats,
        "waitlist": waitlist_stats,
        "escalations": escalation_stats,
    }