"""Voice channel handler - Core TTS and call processing logic.

Exotel webhook handling is now in app/channels/exotel.py
This module provides the core TTS and assistant integration.
"""
from typing import Optional, Dict, Any
import logging
import base64
import httpx

from app.core.middleware import get_current_clinic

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
    Process a voice call turn - core logic for handling caller input.
    Returns reply text and audio URL for TTS.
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
    audio_id = None
    if audio_bytes:
        audio_id = f"voice_{clinic_id}_{caller_phone[-10:]}_{int(__import__('time').time())}"
        _audio_cache[audio_id] = audio_bytes
        # In production, store in Redis with TTL
        audio_url = f"/api/voice/audio/{audio_id}"
    
    return {
        "reply_text": reply_text,
        "audio_url": audio_url,
        "audio_id": audio_id,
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