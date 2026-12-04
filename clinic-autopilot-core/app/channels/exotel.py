"""
Exotel Integration - Unified Voice + WhatsApp Webhook Handler

Exotel supports both Voice and WhatsApp Business API on the same virtual number.
This module handles all Exotel webhooks for a clinic.
"""
from typing import Optional, Dict, Any, List
from datetime import datetime
import logging
import httpx
from fastapi import Request, HTTPException

from app.core.middleware import require_clinic_id, get_current_clinic
from app.core.config import load_clinic_config
from app.channels.voice import process_call, text_to_speech_sarvam
from app.channels.whatsapp import send_whatsapp_message, handle_whatsapp_webhook
from app.assistant.engine import handle_incoming

logger = logging.getLogger(__name__)

# ============================================================
# EXOTEL WEBHOOK HANDLERS
# ============================================================

async def handle_exotel_voice_webhook(
    request: Request,
    clinic_id: str
) -> Dict[str, Any]:
    """
    Handle Exotel voice webhooks (incoming call, DTMF, speech, recording, status).
    
    Exotel sends form-encoded data with these key fields:
    - EventType: incoming_call, dtmf, speech, recording, call_completed
    - From: caller phone number
    - To: Exotel virtual number
    - CallSid: unique call identifier
    - Digits: for DTMF input
    - SpeechResult: for speech recognition
    - RecordingUrl: for call recordings
    - DialCallStatus: for outbound call status
    """
    form = await request.form()
    data = dict(form)
    
    event_type = data.get("EventType", "")
    caller_phone = data.get("From", "")
    call_sid = data.get("CallSid", "")
    
    logger.info(f"Exotel voice webhook: {event_type} from {caller_phone} (CallSid: {call_sid})")
    
    config = get_current_clinic()
    
    if event_type == "incoming_call":
        return await handle_incoming_call(data, clinic_id, config)
    
    elif event_type == "dtmf":
        return await handle_dtmf_input(data, clinic_id, config)
    
    elif event_type == "speech":
        return await handle_speech_input(data, clinic_id, config)
    
    elif event_type == "recording":
        return await handle_recording(data, clinic_id)
    
    elif event_type == "call_completed":
        return await handle_call_completed(data, clinic_id)
    
    else:
        logger.warning(f"Unhandled Exotel event: {event_type}")
        return {"status": "unhandled"}


async def handle_incoming_call(data: Dict, clinic_id: str, config) -> Dict[str, Any]:
    """Handle new incoming call - greet and gather input."""
    caller_phone = data.get("From", "")
    call_sid = data.get("CallSid", "")
    
    # Check if caller has an active conversation
    from app.repo.conversations import get_conversation_state
    state = await get_conversation_state(caller_phone, clinic_id)
    
    # Generate greeting
    if state.get("mode") == "booking":
        greeting = "Welcome back. You were booking an appointment. "
    else:
        greeting = f"Hello! Welcome to {config.name}. "
    
    greeting += (
        "Press 1 to book an appointment. "
        "Press 2 to check your appointments. "
        "Press 3 to speak to our staff. "
        "Or say what you need after the beep."
    )
    
    # Generate TTS audio
    audio_bytes = await text_to_speech_sarvam(
        greeting,
        language_code="en-IN",
        speaker=config.sarvam_speaker
    )
    
    audio_url = None
    if audio_bytes:
        # Store audio temporarily (in production, use Redis/CDN)
        audio_id = f"greeting_{call_sid}"
        # For now, we'll use Exotel's Say verb instead of Play
        pass
    
    # Return ExoML response
    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="en-IN" voice="woman">{greeting}</Say>
    <Gather action="/api/exotel/voice/{clinic_id}/process" method="POST" 
            numDigits="1" timeout="10" speechTimeout="auto" input="dtmf speech">
        <Say language="en-IN" voice="woman">Please make your selection or speak after the beep.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">We didn't receive any input. Please call back later. Goodbye!</Say>
</Response>"""
    
    return {"exoml": exoml, "content_type": "application/xml"}


async def handle_dtmf_input(data: Dict, clinic_id: str, config) -> Dict[str, Any]:
    """Handle DTMF (keypad) input from caller."""
    digits = data.get("Digits", "")
    caller_phone = data.get("From", "")
    call_sid = data.get("CallSid", "")
    
    logger.info(f"DTMF input: {digits} from {caller_phone}")
    
    # Map digits to actions
    if digits == "1":
        reply_text = "Great! Let's book an appointment. Please say the doctor's name or specialty, and your preferred date and time."
    elif digits == "2":
        # Get patient's appointments
        from app.domain.booking import get_patient_appointments
        appointments = await get_patient_appointments(caller_phone, clinic_id)
        if appointments:
            lines = ["Here are your upcoming appointments:"]
            for appt in appointments[:5]:
                time_str = appt.starts_at.strftime("%a, %b %d at %I:%M %p")
                lines.append(f"{time_str} with {appt.doctor_name}")
            reply_text = " ".join(lines)
        else:
            reply_text = "You have no upcoming appointments."
    elif digits == "3":
        # Escalate to staff
        from app.repo.escalations import create_escalation, EscalationKind, EscalationPriority
        from app.repo.patients import get_or_create_patient
        patient = await get_or_create_patient(caller_phone, clinic_id=clinic_id)
        await create_escalation(
            phone=caller_phone,
            patient_id=patient.id,
            kind=EscalationKind.OPS,
            priority=EscalationPriority.NORMAL,
            message="Caller pressed 3 to speak to staff via IVR",
            clinic_id=clinic_id
        )
        reply_text = "I've notified our staff. They'll be with you shortly. Please hold."
    else:
        reply_text = "Invalid option. Press 1 to book, 2 for appointments, 3 for staff."
    
    # Generate TTS and return ExoML with gather for next input
    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="en-IN" voice="woman">{reply_text}</Say>
    <Gather action="/api/exotel/voice/{clinic_id}/process" method="POST"
            numDigits="1" timeout="10" speechTimeout="auto" input="dtmf speech">
        <Say language="en-IN" voice="woman">Press 1 to book, 2 for appointments, 3 for staff, or speak your request.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">Thank you for calling {config.name}. Goodbye!</Say>
</Response>"""
    
    return {"exoml": exoml, "content_type": "application/xml"}


async def handle_speech_input(data: Dict, clinic_id: str, config) -> Dict[str, Any]:
    """Handle speech recognition input from caller."""
    speech_text = data.get("SpeechResult", "")
    caller_phone = data.get("From", "")
    call_sid = data.get("CallSid", "")
    
    logger.info(f"Speech input: '{speech_text}' from {caller_phone}")
    
    if not speech_text or not speech_text.strip():
        reply_text = "I didn't catch that. Could you please repeat?"
    else:
        # Process through our AI assistant engine
        replies = await handle_incoming(caller_phone, speech_text, clinic_id)
        reply_text = " ".join(replies)
    
    # Generate TTS
    audio_bytes = await text_to_speech_sarvam(
        reply_text,
        language_code="en-IN",
        speaker=config.sarvam_speaker
    )
    
    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="en-IN" voice="woman">{reply_text}</Say>
    <Gather action="/api/exotel/voice/{clinic_id}/process" method="POST"
            numDigits="1" timeout="10" speechTimeout="auto" input="dtmf speech">
        <Say language="en-IN" voice="woman">Press 1 to book, 2 for appointments, 3 for staff, or speak your request.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">Thank you for calling {config.name}. Goodbye!</Say>
</Response>"""
    
    return {"exoml": exoml, "content_type": "application/xml"}


async def handle_recording(data: Dict, clinic_id: str) -> Dict[str, Any]:
    """Handle call recording completion."""
    recording_url = data.get("RecordingUrl", "")
    call_sid = data.get("CallSid", "")
    caller_phone = data.get("From", "")
    
    logger.info(f"Recording available for call {call_sid}: {recording_url}")
    
    # Store recording URL in database for later reference
    # Could save to call_logs table
    
    return {"status": "recording_received"}


async def handle_call_completed(data: Dict, clinic_id: str) -> Dict[str, Any]:
    """Handle call completion."""
    call_sid = data.get("CallSid", "")
    caller_phone = data.get("From", "")
    duration = data.get("Duration", "0")
    status = data.get("DialCallStatus", "")
    
    logger.info(f"Call completed: {call_sid} from {caller_phone}, duration: {duration}s, status: {status}")
    
    # Log call details
    # Could save to call_logs table
    
    return {"status": "call_logged"}


# ============================================================
# EXOTEL WHATSAPP WEBHOOK HANDLER
# ============================================================

async def handle_exotel_whatsapp_webhook(
    request: Request,
    clinic_id: str
) -> Dict[str, Any]:
    """
    Handle Exotel WhatsApp Business API webhooks.
    
    Exotel sends JSON payloads for WhatsApp messages.
    """
    payload = await request.json()
    
    logger.info(f"Exotel WhatsApp webhook for clinic {clinic_id}: {payload.get('type', 'unknown')}")
    
    # Exotel WhatsApp webhook format:
    # {
    #   "type": "message",
    #   "message": {
    #     "from": "919876543210",
    #     "to": "918000000000",
    #     "text": {"body": "Hello"},
    #     "timestamp": "1699999999"
    #   }
    # }
    
    # Delegate to our WhatsApp handler
    return await handle_whatsapp_webhook(payload, clinic_id)


# ============================================================
# OUTBOUND CALL / MESSAGE FUNCTIONS
# ============================================================

async def make_outbound_call(
    clinic_id: str,
    to_number: str,
    message: str,
    caller_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Make an outbound call via Exotel API.
    
    Uses Exotel's Connect API to initiate a call and play TTS.
    """
    config = get_current_clinic()
    
    # Generate TTS audio for the message
    audio_bytes = await text_to_speech_sarvam(
        message,
        language_code="en-IN",
        speaker=config.sarvam_speaker
    )
    
    if not audio_bytes:
        return {"success": False, "error": "TTS generation failed"}
    
    # In production, upload audio to a CDN/Exotel and use Play verb
    # For now, we'll use Exotel's Say verb via their API
    
    exotel_sid = config.voice_number  # This should be the Exotel SID
    if not exotel_sid:
        return {"success": False, "error": "Exotel not configured"}
    
    # Exotel Connect API
    # POST https://api.exotel.com/v1/Accounts/{sid}/Calls/connect
    # Parameters: From (caller), To (callee), CallerId (Exotel virtual number), 
    #             Url (ExoML to execute), Method
    
    # This would require Exotel API credentials
    # Implementation depends on having Exotel account set up
    
    return {"success": True, "message": "Outbound call initiated (stub)"}


async def send_exotel_whatsapp(
    clinic_id: str,
    to_number: str,
    message: str,
    template_name: Optional[str] = None,
    template_params: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Send WhatsApp message via Exotel Business API.
    
    Can send either:
    - Session message (within 24h of user message)
    - Template message (outside 24h window, requires approved template)
    """
    config = get_current_clinic()
    
    # Exotel WhatsApp API
    # POST https://api.exotel.com/v1/Accounts/{sid}/Messages/whatsapp
    # Parameters: From, To, Body (for session) or TemplateName + TemplateParams
    
    # This would require Exotel WhatsApp API credentials
    
    return {"success": True, "message": "WhatsApp sent via Exotel (stub)"}


# ============================================================
# UNIFIED ROUTING HELPER
# ============================================================

def get_unified_webhook_urls(clinic_id: str, base_url: str) -> Dict[str, str]:
    """
    Generate webhook URLs for Exotel configuration.
    
    All webhooks route to the same clinic-core instance.
    """
    return {
        "voice_webhook": f"{base_url}/api/exotel/voice/{clinic_id}/webhook",
        "voice_process": f"{base_url}/api/exotel/voice/{clinic_id}/process",
        "whatsapp_webhook": f"{base_url}/api/exotel/whatsapp/{clinic_id}/webhook",
        "status_callback": f"{base_url}/api/exotel/status/{clinic_id}",
    }


# ============================================================
# EXOTEL CONFIGURATION HELPER
# ============================================================

async def configure_exotel_number(
    clinic_id: str,
    exotel_sid: str,
    api_key: str,
    api_token: str,
    virtual_number: str
) -> Dict[str, Any]:
    """
    Configure Exotel virtual number with webhooks.
    
    This would be called during clinic provisioning.
    """
    base_url = "https://your-domain.com"  # Should come from config
    urls = get_unified_webhook_urls(clinic_id, base_url)
    
    # Exotel API calls to set webhooks:
    # 1. Voice URL: urls["voice_webhook"]
    # 2. Voice Method: POST
    # 3. Status Callback: urls["status_callback"]
    # 4. WhatsApp Webhook: urls["whatsapp_webhook"]
    
    # This requires Exotel API credentials and is done during provisioning
    
    return {
        "success": True,
        "configured_urls": urls,
        "message": "Exotel webhooks configured (stub - implement during provisioning)"
    }