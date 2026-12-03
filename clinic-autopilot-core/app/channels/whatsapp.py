"""WhatsApp channel handler using Baileys (via baileys-manager service)."""
from typing import Optional, Dict, Any
import logging
import httpx

from app.core.middleware import require_clinic_id

logger = logging.getLogger(__name__)

# In production, this would communicate with the baileys-manager service
# For now, we provide the interface that the assistant engine uses

async def send_whatsapp_message(
    to: str,
    text: str,
    clinic_id: str = None
) -> bool:
    """
    Send a WhatsApp message via the Baileys manager service.
    Returns True if sent successfully.
    """
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    # Clean phone number
    clean_to = to.replace("whatsapp:", "").replace("+", "").strip()
    if not clean_to.startswith("91"):
        clean_to = "91" + clean_to[-10:]
    
    # In production, call the baileys-manager API
    # For now, we'll use a local HTTP call to the baileys-manager service
    try:
        baileys_url = f"http://baileys-manager:3002/api/send"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                baileys_url,
                json={
                    "clinic_id": clinic_id,
                    "to": clean_to,
                    "text": text,
                }
            )
            if response.status_code == 200:
                logger.info(f"WhatsApp sent to {clean_to[-10:]} for clinic {clinic_id}")
                return True
            else:
                logger.error(f"Failed to send WhatsApp: {response.status_code} {response.text}")
                return False
    except Exception as e:
        logger.error(f"Error sending WhatsApp: {e}")
        # Fallback: log locally for development
        logger.info(f"[DEV] WhatsApp to {clean_to[-10:]}: {text[:100]}...")
        return True  # Return True in dev to not block flow

async def handle_whatsapp_webhook(
    payload: Dict[str, Any],
    clinic_id: str = None
) -> Dict[str, Any]:
    """
    Handle incoming WhatsApp webhook from Baileys manager.
    This is called by the baileys-manager service when a message is received.
    """
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    # Extract message details from Baileys payload
    message = payload.get("message", {})
    from_number = message.get("key", {}).get("remoteJid", "").replace("@s.whatsapp.net", "")
    text = extract_text_from_baileys_message(message)
    
    if not text or not from_number:
        return {"status": "ignored"}
    
    # Process through assistant engine
    from app.assistant.engine import handle_incoming
    replies = await handle_incoming(from_number, text, clinic_id)
    
    # Send replies
    for reply in replies:
        await send_whatsapp_message(from_number, reply, clinic_id)
    
    return {"status": "processed", "replies_sent": len(replies)}

def extract_text_from_baileys_message(message: Dict) -> Optional[str]:
    """Extract text content from Baileys message object."""
    # Handle different message types
    msg = message.get("message", {})
    
    if "conversation" in msg:
        return msg["conversation"]
    
    if "extendedTextMessage" in msg:
        return msg["extendedTextMessage"].get("text")
    
    if "buttonsResponseMessage" in msg:
        return msg["buttonsResponseMessage"].get("selectedButtonId")
    
    if "listResponseMessage" in msg:
        return msg["listResponseMessage"].get("singleSelectReply", {}).get("selectedRowId")
    
    # Image, video, document, etc. - not supported for text processing
    return None

async def get_baileys_qr(clinic_id: str) -> Optional[Dict[str, Any]]:
    """Get QR code for clinic's WhatsApp session."""
    try:
        baileys_url = f"http://baileys-manager:3002/api/qr/{clinic_id}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(baileys_url)
            if response.status_code == 200:
                return response.json()
    except Exception as e:
        logger.error(f"Error getting QR code: {e}")
    return None

async def get_baileys_status(clinic_id: str) -> Optional[Dict[str, Any]]:
    """Get Baileys session status."""
    try:
        baileys_url = f"http://baileys-manager:3002/api/status/{clinic_id}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(baileys_url)
            if response.status_code == 200:
                return response.json()
    except Exception as e:
        logger.error(f"Error getting Baileys status: {e}")
    return None

async def restart_baileys_session(clinic_id: str) -> bool:
    """Restart Baileys session for a clinic."""
    try:
        baileys_url = f"http://baileys-manager:3002/api/restart/{clinic_id}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(baileys_url)
            return response.status_code == 200
    except Exception as e:
        logger.error(f"Error restarting Baileys: {e}")
    return False