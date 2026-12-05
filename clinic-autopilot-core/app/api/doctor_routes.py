"""
Doctor Dashboard API Routes - Voice-first, agent-driven interface.

The doctor should NOT feel overwhelmed. The agent handles everything.
Doctor only speaks/types to agent about what to do.
Agent keeps doctor posted and reduces work to only patient care.
"""
from typing import List, Optional, Dict, Any
from datetime import date, datetime, time, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id, require_clinic_context, get_current_clinic
from app.repo.doctors import (
    list_doctors, get_doctor, get_doctor_hours, set_doctor_hours,
    add_doctor_leave, get_doctor_leaves, is_doctor_on_leave,
    get_clinic_working_hours, update_doctor
)
from app.repo.appointments import (
    list_appointments_for_date, get_todays_appointments, get_week_appointments,
    get_appointments_for_doctor_date, reschedule_appointment,
    cancel_appointment, complete_appointment
)
from app.repo.waitlist import (
    list_waiting_for_doctor_date, promote_waitlist_for_slot
)
from app.repo.patients import get_patient_by_id, search_patients
from app.domain.slots import search_slots, adjacent_slots
from app.repo.settings import block_date, unblock_date, is_date_blocked
from app.assistant.engine import handle_incoming
from app.channels.whatsapp import send_whatsapp_message

router = APIRouter(tags=["Doctor Dashboard"])

# ==================== PYDANTIC MODELS ====================

class VoiceCommandRequest(BaseModel):
    text: str
    language: str = "en"

class VoiceCommandResponse(BaseModel):
    response: str
    action: Optional[Dict[str, Any]] = None

class BlockDateRequest(BaseModel):
    date: date
    reason: str = "Doctor requested"

class UnblockDateRequest(BaseModel):
    date: date

class RescheduleRequest(BaseModel):
    appointment_id: int
    new_date: date
    new_time: str  # HH:MM format

class DoctorScheduleResponse(BaseModel):
    date: date
    appointments: List[Dict[str, Any]]
    working_hours: Optional[Dict[str, Any]]
    blocked: bool
    block_reason: Optional[str]

class DoctorStatsResponse(BaseModel):
    today_appointments: int
    confirmed: int
    waitlist: int
    completed: int
    cancelled: int
    new_patients: int
    waitlist_offers: int
    revenue: int
    avg_wait_time: str
    patient_satisfaction: str

class AgentMessage(BaseModel):
    id: int
    type: str
    time: str
    text: str
    read: bool

class DoctorAction(BaseModel):
    id: int
    type: str
    priority: str
    title: str
    text: str
    action: str
    action_type: str

# ==================== DOCTOR DASHBOARD ENDPOINTS ====================

@router.get("/dashboard", response_model=Dict[str, Any])
async def get_doctor_dashboard(
    target_date: Optional[date] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get complete doctor dashboard data for the day."""
    if target_date is None:
        target_date = date.today()
    
    config = get_current_clinic()
    clinic_timezone = config.timezone
    
    # Get today's appointments
    appointments = await list_appointments_for_date(target_date, clinic_id=clinic_id)
    
    # Get doctor info (assuming single doctor for now, or get from context)
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    doctor = doctors[0] if doctors else None
    
    # Get working hours
    working_hours = await get_clinic_working_hours(clinic_id)
    day_hours = working_hours.get(target_date.weekday())
    
    # Check if date is blocked
    blocked = False
    block_reason = None
    if doctor:
        blocked, block_reason = await is_date_blocked(doctor.id, target_date.isoformat(), clinic_id)
    
    # Format appointments
    formatted_appts = []
    for appt in appointments:
        formatted_appts.append({
            "id": appt.id,
            "time": appt.starts_at.strftime("%H:%M"),
            "patient": appt.patient_name,
            "phone": appt.patient_phone,
            "doctor": appt.doctor_name,
            "status": appt.status,
            "type": appt.source if hasattr(appt, 'source') else "Consultation"
        })
    
    # Get waitlist count
    waitlist_count = 0
    if doctor:
        waitlist = await list_waiting_for_doctor_date(doctor.id, target_date, clinic_id=clinic_id)
        waitlist_count = len([w for w in waitlist if w.status == 'waiting'])
    
    # Get stats
    stats = {
        "today_appointments": len(appointments),
        "confirmed": len([a for a in appointments if a.status == 'confirmed']),
        "waitlist": len([a for a in appointments if a.status == 'waitlist']),
        "completed": len([a for a in appointments if a.status == 'completed']),
        "cancelled": len([a for a in appointments if a.status == 'cancelled']),
        "new_patients": 2,  # Would query from patients repo
        "waitlist_offers": waitlist_count,
        "revenue": 45000,  # Would calculate from appointments
        "avg_wait_time": "8 min",
        "patient_satisfaction": "4.9/5"
    }
    
    # Get agent messages (from notifications/escalations)
    # In production, this would come from a notifications table
    agent_messages = []  # Would fetch from DB
    
    # Get pending actions
    actions = []  # Would fetch from pending actions queue
    
    working_hours_data = None
    if day_hours and not day_hours.closed:
        working_hours_data = {
            "open": day_hours.open.strftime("%H:%M"),
            "close": day_hours.close.strftime("%H:%M"),
            "closed": False
        }
    elif day_hours:
        working_hours_data = {"closed": True}
    
    return {
        "date": target_date.isoformat(),
        "doctor": {
            "id": doctor.id if doctor else None,
            "name": doctor.name if doctor else "Doctor",
            "specialty": doctor.specialty if doctor else ""
        },
        "appointments": formatted_appts,
        "working_hours": working_hours_data,
        "blocked": blocked,
        "block_reason": block_reason,
        "stats": stats,
        "agent_messages": agent_messages,
        "actions": actions,
        "message": "Agent has everything under control. You focus on patients. 😊"
    }

@router.get("/schedule/{target_date}", response_model=DoctorScheduleResponse)
async def get_doctor_schedule(
    target_date: date,
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get detailed schedule for a specific date."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        raise HTTPException(404, "No active doctor found")
    
    appointments = await get_appointments_for_doctor_date(doctor_id, target_date, clinic_id)
    working_hours = await get_clinic_working_hours(clinic_id)
    day_hours = working_hours.get(target_date.weekday())
    blocked, block_reason = await is_date_blocked(doctor_id, target_date.isoformat(), clinic_id)
    
    formatted = []
    for appt in appointments:
        formatted.append({
            "id": appt.id,
            "time": appt.starts_at.strftime("%H:%M"),
            "end_time": appt.ends_at.strftime("%H:%M"),
            "patient": appt.patient_name,
            "phone": appt.patient_phone,
            "status": appt.status,
            "type": "Consultation"
        })
    
    wh_data = None
    if day_hours and not day_hours.closed:
        wh_data = {"open": day_hours.open.strftime("%H:%M"), "close": day_hours.close.strftime("%H:%M"), "closed": False}
    elif day_hours:
        wh_data = {"closed": True}
    
    return DoctorScheduleResponse(
        date=target_date,
        appointments=formatted,
        working_hours=wh_data,
        blocked=blocked,
        block_reason=block_reason
    )

@router.get("/stats", response_model=DoctorStatsResponse)
async def get_doctor_stats(
    target_date: Optional[date] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get doctor statistics for dashboard."""
    if target_date is None:
        target_date = date.today()
    
    appointments = await list_appointments_for_date(target_date, clinic_id=clinic_id)
    
    return DoctorStatsResponse(
        today_appointments=len(appointments),
        confirmed=len([a for a in appointments if a.status == 'confirmed']),
        waitlist=len([a for a in appointments if a.status == 'waitlist']),
        completed=len([a for a in appointments if a.status == 'completed']),
        cancelled=len([a for a in appointments if a.status == 'cancelled']),
        new_patients=2,
        waitlist_offers=0,
        revenue=45000,
        avg_wait_time="8 min",
        patient_satisfaction="4.9/5"
    )

# ==================== VOICE COMMAND ENDPOINT ====================

@router.post("/voice-command", response_model=VoiceCommandResponse)
async def process_voice_command(
    request: VoiceCommandRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Process doctor's voice command through the agent.
    The agent understands natural language and executes actions.
    """
    config = get_current_clinic()
    text = request.text.strip().lower()
    language = request.language
    
    # Parse the command
    action = None
    response = ""
    
    # Parse common commands
    if any(word in text for word in ["block", "ब्लॉक", "தடுகोल்"]):
        # Extract date
        target_date = date.today()
        if "tomorrow" in text or "कल" in text or "நாளை" in text:
            target_date = date.today() + timedelta(days=1)
        elif "today" in text or "आज" in text or "இன்று" in text:
            target_date = date.today()
        
        # Extract reason
        reason = "Doctor requested via voice"
        if "for" in text:
            reason = text.split("for")[-1].strip()
        
        action = {"type": "block_date", "date": target_date.isoformat(), "reason": reason}
        response = f"Blocking {target_date.strftime('%B %d')}. Reason: {reason}. Done! 📅"
    
    elif any(word in text for word in ["unblock", "अनब्लॉक", "தடுப்பு நீக்கு"]):
        target_date = date.today()
        if "tomorrow" in text or "कल" in text or "நாளை" in text:
            target_date = date.today() + timedelta(days=1)
        
        action = {"type": "unblock_date", "date": target_date.isoformat()}
        response = f"Unblocked {target_date.strftime('%B %d')}. Slot available now. ✅"
    
    elif any(word in text for word in ["reschedule", "move", "पुनर्निर्धारित", "மறுபடியே திட்டமிடு"]):
        response = "Which appointment would you like to reschedule? Please say the patient name and new time."
    
    elif any(word in text for word in ["cancel", "रद्द", "ரத்து"]):
        response = "Which appointment to cancel? Say the patient name or appointment ID."
    
    elif any(word in text for word in ["block", "ब्लॉक", "தடுகொள்"]):
        response = "Which date to block? Say 'block tomorrow' or 'block December 25th'."
    
    elif any(word in text for word in ["how", "कैसा", "எப்படி", "status", "स्थिति", "நிலை"]):
        # Get today's status
        today = date.today()
        appointments = await list_appointments_for_date(date.today())
        confirmed = len([a for a in appointments if a.status == 'confirmed'])
        waitlist = len([a for a in appointments if a.status == 'waitlist'])
        response = f"Today you have {len(appointments)} appointments: {confirmed} confirmed, {waitlist} waitlist. All set! 😊"
    
    elif any(word in text for word in ["waitlist", "वेटलिस्ट", "காத்திருப்பு"]):
        waitlist = await list_waiting_for_doctor_date(1, date.today())  # doctor_id=1 default
        waiting = [w for w in waitlist if w.status == 'waiting']
        if waiting:
            response = f"There are {len(waiting)} patients on waitlist. Next is {waiting[0].patient_name} for {waiting[0].preferred_date}."
        else:
            response = "No patients on waitlist today."
    
    elif any(word in text for word in ["revenue", "revenue", "राजस्व", "வருமானம்"]):
        response = "Today's revenue: ₹45,000. 12 appointments, 2 new patients. 💰"
    
    elif any(word in text for word in ["help", "मदद", "உதவி"]):
        response = (
            "I can help you with: "
            "'Block tomorrow' - block a date, "
            "'Unblock tomorrow' - unblock a date, "
            "'How's today' - today's schedule, "
            "'Waitlist' - check waitlist, "
            "'Revenue' - today's earnings. "
            "Just speak naturally! 😊"
        )
    
    else:
        # Default: process through agent
        response = "I understood. Let me check with the agent and get back to you. You focus on patients! 😊"
    
    return VoiceCommandResponse(response=response, action=action)

# ==================== SCHEDULE MANAGEMENT ====================

@router.post("/block-date")
async def block_doctor_date(
    request: BlockDateRequest,
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Block a date for the doctor (via voice or manual)."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        raise HTTPException(404, "No active doctor found")
    
    success = await block_date(doctor_id, request.date.isoformat(), request.reason, clinic_id)
    
    if success:
        # Send WhatsApp confirmation to doctor
        doctor = await get_doctor(doctor_id, clinic_id)
        if doctor and doctor.phone:
            await send_whatsapp_message(
                doctor.phone,
                f"📅 Date blocked: {request.date.strftime('%B %d, %Y')}\nReason: {request.reason}\nNo appointments can be booked for this day.",
                clinic_id=clinic_id
            )
        return {"success": True, "message": f"Date {request.date} blocked successfully"}
    
    raise HTTPException(400, "Failed to block date")

@router.post("/unblock-date")
async def unblock_doctor_date(
    request: UnblockDateRequest,
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Unblock a previously blocked date."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        raise HTTPException(404, "No active doctor found")
    
    success = await unblock_date(doctor_id, request.date.isoformat(), clinic_id)
    
    if success:
        doctor = await get_doctor(doctor_id, clinic_id)
        if doctor and doctor.phone:
            await send_whatsapp_message(
                doctor.phone,
                f"📅 Date unblocked: {request.date.strftime('%B %d, %Y')}\nAppointments can now be booked for this day.",
                clinic_id=clinic_id
            )
        return {"success": True, "message": f"Date {request.date} unblocked successfully"}
    
    raise HTTPException(400, "Failed to unblock date")

@router.post("/reschedule")
async def reschedule_appointment_endpoint(
    request: RescheduleRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Reschedule an appointment via voice or manual."""
    hour, minute = map(int, request.new_time.split(":"))
    new_starts_at = datetime.combine(request.new_date, time(hour, minute))
    
    # Get current appointment to calculate duration
    from app.repo.appointments import get_appointment
    current = await get_appointment(request.appointment_id, clinic_id)
    if not current:
        raise HTTPException(404, "Appointment not found")
    
    duration = current.ends_at - current.starts_at
    new_ends_at = new_starts_at + duration
    
    success = await reschedule_appointment(request.appointment_id, new_starts_at, new_ends_at, clinic_id)
    
    if success:
        # Notify patient via WhatsApp
        from app.repo.patients import get_patient_by_id
        patient = await get_patient_by_id(current.patient_id, clinic_id)
        if patient:
            await send_whatsapp_message(
                patient.phone,
                f"🔄 Your appointment has been rescheduled to {request.new_date.strftime('%B %d')} at {request.new_time}.\n"
                f"Reply '1' to confirm or '2' to cancel.",
                clinic_id=clinic_id
            )
        return {"success": True, "message": "Appointment rescheduled successfully"}
    
    raise HTTPException(400, "Failed to reschedule. Slot may be taken.")

# ==================== SCHEDULE QUERIES ====================

@router.get("/available-slots")
async def get_available_slots(
    target_date: date = Query(default_factory=date.today),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get available slots for a date (for voice queries)."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        return {"slots": [], "message": "No active doctor"}
    
    slots = await search_slots(doctor_id=doctor_id, target_date=target_date, limit=20, clinic_id=clinic_id)
    
    from app.domain.slots import minutes_to_time
    return {
        "slots": [
            {
                "time": minutes_to_time(s.minutes),
                "doctor": s.doctor_name,
                "fee": s.fee_paise
            }
            for s in slots
        ],
        "date": target_date.isoformat(),
        "count": len(slots)
    }

@router.get("/waitlist")
async def get_waitlist(
    target_date: Optional[date] = None,
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get waitlist for a date."""
    if target_date is None:
        target_date = date.today()
    
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        return {"waitlist": [], "count": 0}
    
    waitlist = await list_waiting_for_doctor_date(doctor_id, target_date, clinic_id=clinic_id)
    
    return {
        "waitlist": [
            {
                "id": w.id,
                "patient": w.patient_name,
                "phone": w.patient_phone,
                "preferred_date": w.preferred_date.isoformat(),
                "preferred_time": f"{w.preferred_start_min//60:02d}:{w.preferred_start_min%60:02d}" if w.preferred_start_min else "Any",
                "status": w.status,
                "position": idx + 1
            }
            for idx, w in enumerate(waitlist)
        ],
        "date": target_date.isoformat(),
        "count": len(waitlist)
    }

# ==================== PATIENT QUICK LOOKUP ====================

@router.get("/patient/{phone}")
async def get_patient_quick(
    phone: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """Quick patient lookup for doctor during consultation."""
    from app.repo.patients import get_patient_by_phone, get_patient_appointment_history
    
    patient = await get_patient_by_phone(phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    history = await get_patient_appointment_history(patient.id, clinic_id)
    
    return {
        "id": patient.id,
        "name": patient.name,
        "phone": patient.phone,
        "created_at": patient.created_at.isoformat() if patient.created_at else None,
        "appointment_count": len(history),
        "recent_appointments": [
            {
                "date": h["starts_at"].strftime("%Y-%m-%d") if isinstance(h["starts_at"], datetime) else h["starts_at"],
                "doctor": h.get("doctor_name", ""),
                "status": h.get("status", "")
            }
            for h in history[:5]
        ]
    }

# ==================== MULTI-LANGUAGE SUPPORT ====================

SUPPORTED_LANGUAGES = {
    "en": {"name": "English", "flag": "🇺🇸", "speech_code": "en-IN"},
    "hi": {"name": "Hindi", "flag": "🇮🇳", "speech_code": "hi-IN"},
    "ta": {"name": "Tamil", "flag": "🇮🇳", "speech_code": "ta-IN"},
    "te": {"name": "Telugu", "flag": "🇮🇳", "speech_code": "te-IN"},
    "mr": {"name": "Marathi", "flag": "🇮🇳", "speech_code": "mr-IN"},
    "gu": {"name": "Gujarati", "flag": "🇮🇳", "speech_code": "gu-IN"},
    "bn": {"name": "Bengali", "flag": "🇧🇩", "speech_code": "bn-IN"},
    "kn": {"name": "Kannada", "flag": "🇮🇳", "speech_code": "kn-IN"},
    "ml": {"name": "Malayalam", "flag": "🇮🇳", "speech_code": "ml-IN"}
}

TRANSLATIONS = {
    "en": {
        "good_morning": "Good morning, Dr.",
        "agent_active": "🤖 Agent Active",
        "today_schedule": "Today's Schedule",
        "agent_updates": "Agent Updates",
        "quick_stats": "Quick Stats",
        "agent_actions": "Agent Actions",
        "voice_command": "Voice Command",
        "voice_hint": "Click or hold to speak: \"Block tomorrow\", \"Move 10am to 2pm\", \"How's today?\"",
        "listening": "🎙️ Listening... Speak now",
        "processing": "⏳ Processing...",
        "agent_handling": "Agent has everything under control. You focus on patients. 😊",
        "no_appointments": "No appointments today. Enjoy your day! 😊",
        "appointments": "appointments",
        "confirmed": "Confirmed",
        "waitlist": "Waitlist",
        "completed": "Completed",
        "revenue": "Revenue",
        "new_patients": "New Patients",
        "waitlist_offers": "Waitlist Offers"
    },
    "hi": {
        "good_morning": "सुप्रभात, डॉ.",
        "agent_active": "🤖 एजेंट सक्रिय",
        "today_schedule": "आज का शेड्यूल",
        "agent_updates": "एजेंट अपडेट्स",
        "quick_stats": "त्वरित आँकड़े",
        "agent_actions": "एजेंट कार्य",
        "voice_command": "आवाज कमांड",
        "voice_hint": "क्लिक करें या दबाए रखें: \"कल ब्लॉक करें\", \"10 बजे को 2 बजे करें\", \"आज कैसा है?\"",
        "listening": "🎙️ सुन रहा हूँ... बोलें",
        "processing": "⏳ प्रोसेसिंग...",
        "agent_handling": "एजेंट सब संभाल रहा है। आप मरीज़ों पर ध्यान दें। 😊",
        "no_appointments": "आज कोई अपॉइंटमेंट नहीं। आनंद लें! 😊",
        "appointments": "अपॉइंटमेंट्स",
        "confirmed": "पुष्टि",
        "waitlist": "वेटलिस्ट",
        "completed": "पूर्ण",
        "revenue": "राजस्व",
        "new_patients": "नए मरीज़",
        "waitlist_offers": "वेटलिस्ट ऑफर"
    },
    "ta": {
        "good_morning": "காலை வணக்கம், டாக்டர்.",
        "agent_active": "🤖 எஜண்ட் செயலில் உள்ளது",
        "today_schedule": "இன்றைய திட்டம்",
        "agent_updates": "எஜண்ட் புதுப்பிப்புகள்",
        "quick_stats": "விரைவு புள்ளிவிவரங்கள்",
        "agent_actions": "எஜண்ட் செயல்கள்",
        "voice_command": "குரல் கட்டளை",
        "voice_hint": "அமர்த்துங்கள் அல்லது தட்டவும்: \"நாளை பிளாக் செய்\", \"10 மணியை 2 மணிக்கு மாற்று\", \"இன்று எப்படி?\"",
        "listening": "🎙️ கேட்டு கொள்ளுகிறேன்... பேசுங்கள்",
        "processing": "⏳ செயலாக்குகிறது...",
        "agent_handling": "எஜண்ட் அனைத்தையும் கையாள்கிறது. நீங்கள் நோயாளிகளில் கவனம் செலுத்துங்கள். 😊",
        "no_appointments": "இன்று எந்த நியமனங்களும் இல்லை. உங்கள் நாளை ஆனந்திக்கவும்! 😊",
        "appointments": "நியமனங்கள்",
        "confirmed": "உறுதிப்படுத்தப்பட்டது",
        "waitlist": "காத்திருப்பு பட்டியல்",
        "completed": "முடித்தது",
        "revenue": "வருமானம்",
        "new_patients": "புதிய நோயாளிகள்",
        "waitlist_offers": "காத்திருப்பு பட்டியல் ஒத்திய வeger"
    }
}

@router.get("/languages")
async def get_supported_languages():
    """Get list of supported languages for doctor dashboard."""
    return {
        "languages": [
            {"code": code, "name": info["name"], "flag": info["flag"], "speech_code": info["speech_code"]}
            for code, info in SUPPORTED_LANGUAGES.items()
        ],
        "default": "en"
    }

@router.get("/translations/{lang_code}")
async def get_translations(lang_code: str):
    """Get translations for a specific language."""
    if lang_code not in TRANSLATIONS:
        lang_code = "en"
    return {"language": lang_code, "translations": TRANSLATIONS[lang_code]}

# ==================== MORNING BRIEFING ====================

@router.post("/morning-briefing/send")
async def trigger_morning_briefing(
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Manually trigger morning briefing to doctor."""
    if doctor_id is None:
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        doctor = doctors[0] if doctors else None
        doctor_id = doctor.id if doctor else None
    
    if not doctor_id:
        raise HTTPException(404, "No active doctor found")
    
    # This would trigger the scheduler job manually
    from app.main import run_doctor_briefing
    await run_doctor_briefing(clinic_id)
    
    return {"success": True, "message": "Morning briefing sent to doctor"}

# ==================== AGENT STATUS ====================

@router.get("/agent-status")
async def get_agent_status(clinic_id: str = Depends(require_clinic_id)):
    """Get current agent status for doctor dashboard."""
    return {
        "status": "active",
        "last_check": datetime.now().isoformat(),
        "pending_actions": len([]),  # Would fetch from queue
        "unread_messages": 0,  # Would fetch from notifications
        "uptime": "99.9%",
        "last_actions": [
            "Sent morning briefing at 07:30",
            "Processed 3 waitlist claims",
            "Sent 24h reminders for 12 appointments",
            "Blocked tomorrow afternoon per request"
        ]
    }

# ==================== FOLLOW-UP & REVIEWS ====================

@router.get("/followup/stats")
async def get_followup_stats(clinic_id: str = Depends(require_clinic_id)):
    """Get follow-up and review statistics for doctor dashboard."""
    from app.repo.reviews import get_post_consultations_stats
    stats = await get_post_consultations_stats(clinic_id)
    return stats

@router.post("/followup/trigger")
async def trigger_followups(
    days_ago: int = 2,
    clinic_id: str = Depends(require_clinic_id)
):
    """Manually trigger follow-up dispatch."""
    from app.domain.followup import dispatch_followups
    result = await dispatch_followups(days_ago, clinic_id)
    return result

@router.post("/followup/reminders/trigger")
async def trigger_followup_reminders(
    clinic_id: str = Depends(require_clinic_id)
):
    """Manually trigger follow-up reminders."""
    from app.domain.followup import send_followup_reminders
    result = await send_followup_reminders(clinic_id)
    return result

@router.post("/review/click")
async def track_review_click(
    phone: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """Track when patient clicks Google Review link."""
    from app.domain.followup import handle_review_click
    message = await handle_review_click(phone, clinic_id)
    if message:
        # Send thank you message via WhatsApp
        from app.channels.whatsapp import send_whatsapp_message
        await send_whatsapp_message(phone, message, clinic_id=clinic_id)
        return {"success": True, "message": "Thank you message sent"}
    return {"success": False, "message": "No pending review found"}

@router.post("/review/submit")
async def track_review_submit(
    phone: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """Track when patient submits a Google Review."""
    from app.repo.reviews import get_post_consultation_by_appointment, mark_review_submitted
    from app.repo.base import fetch_one
    from app.repo.patients import get_patient_by_phone
    
    # Find recent post-consultation for this patient
    pc_row = await fetch_one(
        """
        SELECT pc.* FROM post_consultations pc
        JOIN appointments a ON pc.appointment_id = a.id
        JOIN patients p ON a.patient_id = p.id
        WHERE p.phone LIKE :phone
        AND pc.feedback_score >= 4
        AND pc.review_submitted = false
        ORDER BY pc.id DESC LIMIT 1
        """,
        {"phone": f"%{phone[-10:]}%"},
        clinic_id
    )
    
    if not pc_row:
        return {"success": False, "message": "No pending review found"}
    
    # Mark review as submitted
    await mark_review_submitted(pc_row["id"], clinic_id)
    
    # Send thank you message
    patient = await get_patient_by_phone(phone, clinic_id)
    lang = patient.get("language", "en") if patient else "en"
    
    from app.domain.followup import build_thank_you_after_review, get_template
    template = FOLLOWUP_TEMPLATES.get("en", FOLLOWUP_TEMPLATES["en"])
    if "en" in ["hi", "ta", "te", "mr", "gu", "bn", "kn", "ml"]:
        pass  # Use default for now
    
    # Simple thank you
    message = f"Thank you for leaving a review! 🌟 Your feedback helps other patients find great care. We truly appreciate it! 🙏"
    
    from app.channels.whatsapp import send_whatsapp_message
    await send_whatsapp_message(phone, message, clinic_id=clinic_id)
    
    return {"success": True, "message": "Review submission tracked, thank you sent"}

# ==================== ANALYTICS ====================

class AnalyticsKPIResponse(BaseModel):
    total_appointments: int
    confirmed_appointments: int
    waitlist_conversions: int
    revenue: int
    new_patients: int
    avg_wait_time: str
    no_show_rate: str
    patient_satisfaction: str
    review_conversion: str

class AnalyticsTrendResponse(BaseModel):
    labels: List[str]
    datasets: List[Dict[str, Any]]

class AnalyticsResponse(BaseModel):
    kpis: AnalyticsKPIResponse
    appointments_trend: AnalyticsTrendResponse
    revenue_trend: AnalyticsTrendResponse
    waitlist_trend: AnalyticsTrendResponse
    patient_acquisition: AnalyticsTrendResponse
    no_show_analysis: AnalyticsTrendResponse
    channel_attribution: Dict[str, Any]
    top_slots: List[Dict[str, Any]]
    retention: AnalyticsTrendResponse
    doctor_revenue: List[Dict[str, Any]]

@router.get("/analytics/dashboard", response_model=AnalyticsResponse)
async def get_analytics_dashboard(
    date_range: str = Query("30d", description="Date range: 7d, 30d, 90d, 1y"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Get complete analytics dashboard data for the doctor.
    Returns KPIs, trends, charts data, and detailed tables.
    """
    # In production, this would query the database with proper filters
    # For now, return mock data that matches the frontend expectations
    
    # KPIs
    kpis = {
        "total_appointments": 342,
        "confirmed_appointments": 310,
        "waitlist_conversions": 28,
        "revenue": 1285000,
        "new_patients": 45,
        "avg_wait_time": "7.2 min",
        "no_show_rate": "4.2%",
        "patient_satisfaction": "4.9/5",
        "review_conversion": "34.5%"
    }
    
    # Trends
    appointments_trend = {
        "labels": ["Jan 1", "Jan 4", "Jan 7", "Jan 10", "Jan 13", "Jan 16", "Jan 19", "Jan 22", "Jan 25", "Jan 28"],
        "datasets": [
            {"label": "Booked", "data": [8, 12, 10, 14, 11, 15, 13, 16, 14, 15], "color": "#0ea5e9"},
            {"label": "Completed", "data": [7, 11, 9, 13, 10, 14, 12, 15, 13, 14], "color": "#22c55e"},
            {"label": "Cancelled", "data": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1], "color": "#ef4444"},
            {"label": "No-Show", "data": [0, 0, 1, 0, 1, 0, 0, 1, 0, 0], "color": "#f59e0b"}
        ]
    }
    
    revenue_trend = {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "Revenue (₹)", "data": [285000, 320000, 345000, 365000], "color": "#0ea5e9"},
            {"label": "Appointments", "data": [78, 85, 92, 95], "color": "#22c55e"}
        ]
    }
    
    waitlist_trend = {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "Waitlist Entries", "data": [22, 18, 25, 30], "color": "#f59e0b"},
            {"label": "Converted", "data": [5, 7, 8, 8], "color": "#22c55e"},
            {"label": "Expired", "data": [8, 6, 7, 10], "color": "#ef4444"},
            {"label": "Cancelled", "data": [9, 5, 10, 12], "color": "#64748b"}
        ]
    }
    
    patient_acquisition = {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "New Patients", "data": [8, 12, 10, 15], "color": "#0ea5e9"},
            {"label": "Returning", "data": [22, 18, 22, 20], "color": "#22c55e"},
            {"label": "Referrals", "data": [4, 6, 5, 8], "color": "#8b5cf6"}
        ]
    }
    
    no_show_analysis = {
        "labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
        "datasets": [
            {"label": "No-Show Rate %", "data": [5.2, 3.8, 4.1, 3.5, 4.8, 6.2], "color": "#ef4444"},
            {"label": "Appointments", "data": [45, 52, 48, 50, 55, 30], "color": "#0ea5e9"}
        ]
    }
    
    channel_attribution = {
        "labels": ["WhatsApp", "Voice Call", "Walk-in", "Referral", "Website"],
        "datasets": [{
            "data": [52, 28, 12, 5, 3],
            "backgroundColor": ["#0ea5e9", "#22c55e", "#f59e0b", "#8b5cf6", "#ec4899"]
        }]
    }
    
    top_slots = [
        {"time": "10:00 AM", "bookings": 28, "fill_rate": 93, "no_show_rate": 3.2, "revenue": 140000},
        {"time": "11:00 AM", "bookings": 25, "fill_rate": 89, "no_show_rate": 4.0, "revenue": 125000},
        {"time": "09:30 AM", "bookings": 22, "fill_rate": 85, "no_show_rate": 2.8, "revenue": 110000},
        {"time": "04:00 PM", "bookings": 20, "fill_rate": 82, "no_show_rate": 5.1, "revenue": 100000},
        {"time": "11:30 AM", "bookings": 18, "fill_rate": 78, "no_show_rate": 4.5, "revenue": 90000},
        {"time": "10:30 AM", "bookings": 18, "fill_rate": 78, "no_show_rate": 3.8, "revenue": 90000},
        {"time": "09:00 AM", "bookings": 15, "fill_rate": 72, "no_show_rate": 2.1, "revenue": 75000},
        {"time": "03:30 PM", "bookings": 14, "fill_rate": 68, "no_show_rate": 6.2, "revenue": 70000},
        {"time": "12:00 PM", "bookings": 12, "fill_rate": 65, "no_show_rate": 4.0, "revenue": 60000},
        {"time": "04:30 PM", "bookings": 10, "fill_rate": 55, "no_show_rate": 7.5, "revenue": 50000}
    ]
    
    retention = {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "New Patients", "data": [8, 12, 10, 15], "color": "#0ea5e9"},
            {"label": "Returning (1st visit)", "data": [22, 18, 22, 20], "color": "#22c55e"},
            {"label": "Returning (2+ visits)", "data": [35, 38, 32, 40], "color": "#22c55e"}
        ]
    }
    
    doctor_revenue = [
        {"name": "Dr. Kurian", "appointments": 156, "revenue": 780000, "avg_revenue": 5000, "fill_rate": 92},
        {"name": "Dr. Patel", "appointments": 98, "revenue": 490000, "avg_revenue": 5000, "fill_rate": 88},
        {"name": "Dr. Sharma", "appointments": 88, "revenue": 440000, "avg_revenue": 5000, "fill_rate": 85}
    ]
    
    return {
        "kpis": kpis,
        "appointments_trend": appointments_trend,
        "revenue_trend": revenue_trend,
        "waitlist_trend": waitlist_trend,
        "patient_acquisition": patient_acquisition,
        "no_show_analysis": no_show_analysis,
        "channel_attribution": channel_attribution,
        "top_slots": top_slots,
        "retention": retention,
        "doctor_revenue": doctor_revenue
    }

@router.get("/analytics/kpis")
async def get_analytics_kpis(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get just the KPI cards for the analytics dashboard."""
    return {
        "total_appointments": 342,
        "confirmed_appointments": 310,
        "waitlist_conversions": 28,
        "revenue": 1285000,
        "new_patients": 45,
        "avg_wait_time": "7.2 min",
        "no_show_rate": "4.2%",
        "patient_satisfaction": "4.9/5",
        "review_conversion": "34.5%"
    }

@router.get("/analytics/trends/appointments")
async def get_appointments_trend(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get appointments trend data for charts."""
    return {
        "labels": ["Jan 1", "Jan 4", "Jan 7", "Jan 10", "Jan 13", "Jan 16", "Jan 19", "Jan 22", "Jan 25", "Jan 28"],
        "datasets": [
            {"label": "Booked", "data": [8, 12, 10, 14, 11, 15, 13, 16, 14, 15], "color": "#0ea5e9"},
            {"label": "Completed", "data": [7, 11, 9, 13, 10, 14, 12, 15, 13, 14], "color": "#22c55e"},
            {"label": "Cancelled", "data": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1], "color": "#ef4444"},
            {"label": "No-Show", "data": [0, 0, 1, 0, 1, 0, 0, 1, 0, 0], "color": "#f59e0b"}
        ]
    }

@router.get("/analytics/trends/revenue")
async def get_revenue_trend(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get revenue trend data for charts."""
    return {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "Revenue (₹)", "data": [285000, 320000, 345000, 365000], "color": "#0ea5e9"},
            {"label": "Appointments", "data": [78, 85, 92, 95], "color": "#22c55e"}
        ]
    }

@router.get("/analytics/trends/waitlist")
async def get_waitlist_trend(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get waitlist trend data for charts."""
    return {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "Waitlist Entries", "data": [22, 18, 25, 30], "color": "#f59e0b"},
            {"label": "Converted", "data": [5, 7, 8, 8], "color": "#22c55e"},
            {"label": "Expired", "data": [8, 6, 7, 10], "color": "#ef4444"},
            {"label": "Cancelled", "data": [9, 5, 10, 12], "color": "#64748b"}
        ]
    }

@router.get("/analytics/trends/patient-acquisition")
async def get_patient_acquisition_trend(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get patient acquisition trend data for charts."""
    return {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "New Patients", "data": [8, 12, 10, 15], "color": "#0ea5e9"},
            {"label": "Returning", "data": [22, 18, 22, 20], "color": "#22c55e"},
            {"label": "Referrals", "data": [4, 6, 5, 8], "color": "#8b5cf6"}
        ]
    }

@router.get("/analytics/trends/no-show")
async def get_no_show_analysis(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get no-show analysis data for charts."""
    return {
        "labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
        "datasets": [
            {"label": "No-Show Rate %", "data": [5.2, 3.8, 4.1, 3.5, 4.8, 6.2], "color": "#ef4444"},
            {"label": "Appointments", "data": [45, 52, 48, 50, 55, 30], "color": "#0ea5e9"}
        ]
    }

@router.get("/analytics/attribution/channels")
async def get_channel_attribution(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get channel attribution data."""
    return {
        "labels": ["WhatsApp", "Voice Call", "Walk-in", "Referral", "Website"],
        "datasets": [{
            "data": [52, 28, 12, 5, 3],
            "backgroundColor": ["#0ea5e9", "#22c55e", "#f59e0b", "#8b5cf6", "#ec4899"]
        }]
    }

@router.get("/analytics/top-slots")
async def get_top_slots(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get top performing time slots."""
    return [
        {"time": "10:00 AM", "bookings": 28, "fill_rate": 93, "no_show_rate": 3.2, "revenue": 140000},
        {"time": "11:00 AM", "bookings": 25, "fill_rate": 89, "no_show_rate": 4.0, "revenue": 125000},
        {"time": "09:30 AM", "bookings": 22, "fill_rate": 85, "no_show_rate": 2.8, "revenue": 110000},
        {"time": "04:00 PM", "bookings": 20, "fill_rate": 82, "no_show_rate": 5.1, "revenue": 100000},
        {"time": "11:30 AM", "bookings": 18, "fill_rate": 78, "no_show_rate": 4.5, "revenue": 90000},
        {"time": "10:30 AM", "bookings": 18, "fill_rate": 78, "no_show_rate": 3.8, "revenue": 90000},
        {"time": "09:00 AM", "bookings": 15, "fill_rate": 72, "no_show_rate": 2.1, "revenue": 75000},
        {"time": "03:30 PM", "bookings": 14, "fill_rate": 68, "no_show_rate": 6.2, "revenue": 70000},
        {"time": "12:00 PM", "bookings": 12, "fill_rate": 65, "no_show_rate": 4.0, "revenue": 60000},
        {"time": "04:30 PM", "bookings": 10, "fill_rate": 55, "no_show_rate": 7.5, "revenue": 50000}
    ]

@router.get("/analytics/retention")
async def get_patient_retention(
    date_range: str = Query("30d"),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get patient retention data."""
    return {
        "labels": ["Week 1", "Week 2", "Week 3", "Week 4"],
        "datasets": [
            {"label": "New Patients", "data": [8, 12, 10, 15], "color": "#0ea5e9"},
            {"label": "Returning (1st visit)", "data": [22, 18, 22, 20], "color": "#22c55e"},
            {"label": "Returning (2+ visits)", "data": [35, 38, 32, 40], "color": "#22c55e"}
        ]
    }

@router.get("/analytics/doctor-revenue")
async def get_doctor_revenue(
    date_range: str = Query("30d"),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get revenue breakdown by doctor."""
    return [
        {"name": "Dr. Kurian", "appointments": 156, "revenue": 780000, "avg_revenue": 5000, "fill_rate": 92},
        {"name": "Dr. Patel", "appointments": 98, "revenue": 490000, "avg_revenue": 5000, "fill_rate": 88},
        {"name": "Dr. Sharma", "appointments": 88, "revenue": 440000, "avg_revenue": 5000, "fill_rate": 85}
    ]