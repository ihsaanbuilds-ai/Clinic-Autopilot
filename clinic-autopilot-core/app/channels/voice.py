"""Voice channel handler for Exotel integration with Sarvam TTS."""
from typing import Optional, Dict, Any
import logging
import base64
import httpx

from app.core.middleware import require_clinic_id
from app.core.config import get_current_clinic

logger = logging.getLogger(__name__)

# In-memory cache for generated audio (in production, use Redis)
_audio_cache: Dict[str, bytes] = {}

async def process_call(
    clinic_id: str,
    caller_text: str,
    caller_phone: str,
    language_code: str = "en-IN"
) -> Dict[str, Any]:
    """
    Process a voice call turn from Exotel.
    Returns reply text and audio URL.
    """
    config = get_current_clinic()
    
    logger.info(f"Voice call from {caller_phone}: {caller_text[:50]}")
    
    # Handle empty input (call start)
    if not caller_text or not caller_text.strip():
        reply_text = (
            f"Hello! Welcome to {config.name}. "
            f"How can I help you today? You can book an appointment, "
            f"check your schedule, or speak to our staff."
        )
    else:
        # Process through assistant engine
        from app.assistant.engine import handle_incoming
        replies = await handle_incoming(caller_phone, caller_text, clinic_id)
        reply_text = " ".join(replies)
    
    # Generate TTS audio
    audio_bytes = await text_to_speech_sarvam(
        reply_text,
        language_code=language_code,
        speaker=config.sarvam_speaker
    )
    
    audio_url = None
    if audio_bytes:
        audio_id = f"voice_{clinic_id}_{caller_phone[-10:]}_{int(__import__('time').time())}"
        _audio_cache[audio_id] = audio_bytes
        # In production, store in Redis with TTL
        audio_url = f"/api/voice/audio/{audio_id}"
    
    return {
        "reply_text": reply_text,
        "audio_url": audio_url,
        "audio_id": audio_id if audio_bytes else None,
    }

async def text_to_speech_sarvam(
    text: str,
    language_code: str = "en-IN",
    speaker: str = "kavya"
) -> Optional[bytes]:
    """
    Generate speech using Sarvam AI TTS.
    Returns audio bytes (WAV format) or None on failure.
    """
    api_key = get_current_clinic().sarvam_api_key
    if not api_key:
        logger.warning("Sarvam API key not configured")
        return None
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "https://api.sarvam.ai/text-to-speech",
                headers={
                    "api-subscription-key": api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "inputs": [text],
                    "target_language_code": language_code,
                    "speaker": speaker,
                    "model": "bulbul:v1",
                    "enable_preprocessing": True,
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                # Sarvam returns base64 encoded audio
                audio_b64 = data.get("audios", [None])[0]
                if audio_b64:
                    return base64.b64decode(audio_b64)
            else:
                logger.error(f"Sarvam TTS error: {response.status_code} {response.text}")
    except Exception as e:
        logger.error(f"Sarvam TTS exception: {e}")
    
    return None

async def get_audio_stream(audio_id: str) -> Optional[bytes]:
    """Get cached audio stream."""
    return _audio_cache.get(audio_id)

def clear_audio_cache(audio_id: str = None):
    """Clear audio cache."""
    global _audio_cache
    if audio_id:
        _audio_cache.pop(audio_id, None)
    else:
        _audio_cache.clear()

# Exotel webhook handlers
async def handle_exotel_voice_webhook(
    payload: Dict[str, Any],
    clinic_id: str = None
) -> Dict[str, Any]:
    """
    Handle Exotel voice webhook (incoming call, recording, etc.).
    """
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    event_type = payload.get("EventType", "")
    
    if event_type == "incoming_call":
        # New incoming call - return ExoML to greet and gather input
        return generate_exoml_greeting(clinic_id)
    
    elif event_type == "dtmf" or event_type == "speech":
        # Caller pressed keys or spoke
        caller_input = payload.get("Digits") or payload.get("SpeechResult", "")
        caller_phone = payload.get("From", "")
        
        result = await process_call(clinic_id, caller_input, caller_phone)
        
        # Return ExoML with TTS and gather next input
        return generate_exoml_response(
            result["reply_text"],
            result.get("audio_url"),
            clinic_id
        )
    
    elif event_type == "recording":
        # Call recording completed
        recording_url = payload.get("RecordingUrl", "")
        logger.info(f"Call recording available: {recording_url}")
        return {"status": "recording_received"}
    
    elif event_type == "call_completed":
        # Call ended
        duration = payload.get("Duration", 0)
        logger.info(f"Call completed: {duration}s from {payload.get('From')}")
        return {"status": "call_completed"}
    
    return {"status": "unhandled"}

def generate_exoml_greeting(clinic_id: str) -> Dict[str, Any]:
    """Generate ExoML for initial greeting."""
    config = get_current_clinic()
    
    # ExoML response for Exotel
    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="en-IN" voice="woman">
        Hello! Welcome to {config.name}. 
        Press 1 to book an appointment. 
        Press 2 to check your appointments. 
        Press 3 to speak to our staff.
    </Say>
    <Gather action="/api/voice/{clinic_id}/process" method="POST" numDigits="1" timeout="10">
        <Say language="en-IN" voice="woman">Please make your selection.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">We didn't receive any input. Please call back later.</Say>
</Response>"""
    
    return {"exoml": exoml, "content_type": "application/xml"}

def generate_exoml_response(
    text: str,
    audio_url: Optional[str],
    clinic_id: str
) -> Dict[str, Any]:
    """Generate ExoML for TTS response with gather."""
    # If we have audio URL, use Play; otherwise use Say
    if audio_url:
        voice_element = f'<Play>{audio_url}</Play>'
    else:
        # Escape XML
        safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        voice_element = f'<Say language="en-IN" voice="woman">{safe_text}</Say>'
    
    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    {voice_element}
    <Gather action="/api/voice/{clinic_id}/process" method="POST" numDigits="1" timeout="10" speechTimeout="auto">
        <Say language="en-IN" voice="woman">Press any key or say something to continue.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">Thank you for calling {config.name}. Goodbye!</Say>
</Response>"""
    
    return {"exoml": exoml, "content_type": "application/xml"}

async def handle_speech_input(
    clinic_id: str,
    speech_result: str,
    caller_phone: str
) -> Dict[str, Any]:
    """Process speech input from Exotel."""
    result = await process_call(clinic_id, speech_result, caller_phone)
    return generate_exoml_response(
        result["reply_text"],
        result.get("audio_url"),
        clinic_id
    )