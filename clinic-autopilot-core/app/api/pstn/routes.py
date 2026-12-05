"""
PSTN (Traditional Phone) API Routes - Twilio webhook handlers.

Handles inbound/outbound calls via Twilio SIP trunk.
Integrates with existing voice pipeline (Sarvam TTS + Assistant engine).
"""
from typing import Optional, Dict, Any, List
from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Request, Query, Body
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id, require_clinic_context
from app.core.middleware import get_current_clinic
from app.channels.pstn.twilio_client import pstn_client, CallDirection, CallStatus
from app.channels.voice import text_to_speech_sarvam
from app.assistant.engine import handle_incoming
from app.core.middleware import require_clinic_id

router = APIRouter(prefix="/api/pstn", tags=["PSTN Voice"])


# ==================== PYDANTIC MODELS ====================

class MakeCallRequest(BaseModel):
    to_number: str
    from_number: Optional[str] = None
    record: bool = True
    status_callback_url: Optional[str] = None


class CallResponse(BaseModel):
    call_sid: str
    status: str
    direction: str
    from_number: str
    to_number: str
    started_at: datetime


class CallStatusUpdate(BaseModel):
    call_sid: str
    call_status: str
    call_duration: Optional[str] = None
    recording_url: Optional[str] = None


# ==================== VOICE WEBHOOKS ====================

@router.post("/voice/{clinic_id}")
async def handle_incoming_call(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Handle incoming call webhook from Twilio.
    Returns TwiML for initial greeting and input gathering.
    """
    form = await request.form()
    data = dict(form)
    
    logger.info(f"Incoming call for clinic {clinic_id}: {data.get('CallSid')}")
    
    twiml = pstn_client.handle_incoming_call(data, clinic_id)
    
    from fastapi.responses import Response
    return Response(content=twiml, media_type="application/xml")


@router.post("/voice/{clinic_id}/process")
async def process_voice_input(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Process user input (DTMF or speech) after initial greeting.
    """
    form = await request.form()
    data = dict(form)
    
    logger.info(f"Processing voice input for clinic {clinic_id}: {data}")
    
    twiml = pstn_client.process_user_input(data, clinic_id)
    
    from fastapi.responses import Response
    return Response(content=twiml, media_type="application/xml")


# ==================== BOOKING FLOW ====================

@router.post("/voice/{clinic_id}/booking/date")
async def booking_date_input(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Handle date input for booking."""
    form = await request.form()
    data = dict(form)
    
    # Process date input through assistant
    speech_result = data.get("SpeechResult", "")
    digits = data.get("Digits", "")
    from_number = data.get("From", "")
    
    # Parse date from speech/digits
    from app.domain.slots import parse_time_input
    from app.repo.doctors import find_doctor_by_hint
    
    # For now, redirect to time selection
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Gather input="speech" timeout="10" speechTimeout="auto" action="/api/pstn/voice/{clinic_id}/booking/time" method="POST" speechModel="phone_call" language="en-IN">
        <Say voice="alice" language="en-IN">What time would you prefer? You can say a time like 10 AM or 2:30 PM.</Say>
    </Gather>
    <Say voice="alice" language="en-IN">We didn't catch that. Please call back later.</Say>
    <Hangup/>
</Response>"""
    
    from fastapi.responses import Response
    return Response(content=twiml, media_type="application/xml")


@router.post("/voice/{clinic_id}/booking/time")
async def booking_time_input(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Handle time input for booking."""
    form = await request.form()
    data = dict(form)
    
    speech_result = data.get("SpeechResult", "")
    digits = data.get("Digits", "")
    from_number = data.get("From", "")
    
    # Parse time and book appointment
    from app.domain.booking import book_appointment
    from app.domain.slots import parse_time_input
    from app.repo.patients import get_or_create_patient
    
    # Parse time
    time_minutes = parse_time_input(speech_result) if speech_result else parse_time_input(digits) if digits else None
    
    if time_minutes is not None:
        # Try to book
        patient = await get_or_create_patient(from_number, clinic_id=clinic_id)
        # Simplified - would need doctor selection
        
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="alice" language="en-IN">Got it. Let me check availability for that time.</Say>
    <Redirect>/api/pstn/voice/{clinic_id}</Redirect>
</Response>"""
    
    from fastapi.responses import Response
    return Response(content=twiml, media_type="application/xml")


# ==================== APPOINTMENTS LIST ====================

@router.post("/voice/{clinic_id}/appointments/list")
async def list_appointments_voice(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """List appointments via voice."""
    form = await request.form()
    data = dict(form)
    
    from_number = data.get("From", "")
    
    from app.domain.booking import get_patient_appointments
    appointments = await get_patient_appointments(from_number, clinic_id)
    
    from fastapi.responses import Response
    if not appointments:
        twiml = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="alice" language="en-IN">You have no upcoming appointments.</Say>
    <Hangup/>
</Response>"""
    else:
        lines = ["<Response>"]
        lines.append("<Say voice=\"alice\" language=\"en-IN\">Here are your upcoming appointments:</Say>")
        for appt in appointments[:5]:
            time_str = appt.starts_at.strftime("%A, %B %d at %I:%M %p")
            lines.append(f"<Say voice=\"alice\" language=\"en-IN\">{time_str} with {appt.doctor_name}</Say>")
        lines.append("<Hangup/>")
        lines.append("</Response>")
        twiml = "\n".join(lines)
    
    return Response(content=twiml, media_type="application/xml")


# ==================== OUTBOUND CALLS ====================

class MakeCallRequest(BaseModel):
    to_number: str
    from_number: Optional[str] = None
    record: bool = True
    status_callback_url: Optional[str] = None


class CallResponse(BaseModel):
    call_sid: str
    status: str
    direction: str
    from_number: str
    to_number: str
    started_at: datetime


@router.post("/calls", response_model=CallResponse)
async def make_outbound_call(
    request: MakeCallRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Initiate an outbound call."""
    if not pstn_client.is_configured():
        raise HTTPException(503, "Twilio not configured")
    
    result = pstn_client.make_call(
        to_number=request.to_number,
        clinic_id=clinic_id,
        from_number=request.from_number,
        status_callback_url=request.status_callback_url,
        record=request.record,
    )
    
    return CallResponse(
        call_sid=result["call_sid"],
        status=result["status"],
        direction="outbound",
        from_number=request.from_number or "default",
        to_number=request.to_number,
        started_at=datetime.now(),
    )


@router.get("/calls")
async def list_active_calls(
    clinic_id: str = Depends(require_clinic_id)
):
    """List active calls for a clinic."""
    calls = pstn_client.list_active_calls(clinic_id)
    
    return {
        "calls": [
            {
                "call_sid": c.call_sid,
                "direction": c.direction.value,
                "from_number": c.from_number,
                "to_number": c.to_number,
                "status": c.status.value,
                "started_at": c.started_at.isoformat(),
                "answered_at": c.answered_at.isoformat() if c.answered_at else None,
            }
            for c in calls
        ]
    }


@router.get("/calls/{call_sid}")
async def get_call_details(
    call_sid: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get call details."""
    call = pstn_client.get_call_details(call_sid)
    if not call:
        raise HTTPException(404, "Call not found")
    
    return {
        "call_sid": call.call_sid,
        "direction": call.direction.value,
        "from_number": call.from_number,
        "to_number": call.to_number,
        "status": call.status.value,
        "started_at": call.started_at.isoformat(),
        "answered_at": call.answered_at.isoformat() if call.answered_at else None,
        "ended_at": call.ended_at.isoformat() if call.ended_at else None,
        "recording_sid": call.recording_sid,
    }


@router.post("/calls/{call_sid}/end")
async def end_call(
    call_sid: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """End an active call."""
    success = pstn_client.end_call(call_sid)
    if not success:
        raise HTTPException(404, "Call not found")
    return {"success": True, "message": "Call ended"}


# ==================== STATUS CALLBACKS ====================

@router.post("/status/{clinic_id}")
async def handle_status_callback(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Handle call status callbacks from Twilio."""
    form = await request.form()
    data = dict(form)
    
    result = pstn_client.handle_status_callback(data, clinic_id)
    return result


@router.post("/recording/{clinic_id}")
async def handle_recording_callback(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """Handle recording completion callback."""
    form = await request.form()
    data = dict(form)
    
    result = pstn_client.handle_recording_callback(data, clinic_id)
    return result


# ==================== RECORDING ACCESS ====================

@router.get("/recordings/{recording_sid}")
async def get_recording(
    recording_sid: str,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get recording details."""
    # In production, would fetch from Twilio
    return {
        "recording_sid": recording_sid,
        "url": f"https://api.twilio.com/2010-04-01/Accounts/.../Recordings/{recording_sid}.mp3",
        "duration": "00:02:30",
        "channels": 1,
    }


# ==================== UTILITY ENDPOINTS ====================

@router.get("/health")
async def pstn_health():
    """Health check for PSTN service."""
    return {
        "status": "healthy",
        "twilio_configured": pstn_client.is_configured(),
        "active_calls": len(pstn_client.active_calls),
    }


@router.get("/config")
async def get_pstn_config(
    clinic_id: str = Depends(require_clinic_id)
):
    """Get PSTN configuration for a clinic."""
    return {
        "twilio_configured": pstn_client.is_configured(),
        "phone_number": pstn_client.phone_number,
        "webhook_base_url": pstn_client.webhook_base_url,
    }