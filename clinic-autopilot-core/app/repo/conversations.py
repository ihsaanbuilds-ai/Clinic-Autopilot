"""Conversations repository - manages WhatsApp conversation state."""
from typing import Dict, Any, Optional
import json
from app.repo.base import fetch_one, execute, require_clinic_id

async def get_conversation_state(phone: str, clinic_id: str = None) -> Dict[str, Any]:
    """Get conversation state for a phone number."""
    row = await fetch_one(
        "SELECT state FROM conversations WHERE phone = :phone",
        {"phone": phone},
        clinic_id
    )
    if row and row["state"]:
        return row["state"] if isinstance(row["state"], dict) else json.loads(row["state"])
    return {}

async def save_conversation_state(phone: str, state: Dict[str, Any], clinic_id: str = None) -> bool:
    """Save or update conversation state."""
    state_json = json.dumps(state)
    
    result = await execute(
        """
        INSERT INTO conversations (phone, state, updated_at)
        VALUES (:phone, :state, NOW())
        ON CONFLICT (phone) DO UPDATE SET
            state = :state,
            updated_at = NOW()
        """,
        {"phone": phone, "state": state_json},
        clinic_id
    )
    return result > 0

async def clear_conversation(phone: str, clinic_id: str = None) -> bool:
    """Clear conversation state."""
    result = await execute(
        "DELETE FROM conversations WHERE phone = :phone",
        {"phone": phone},
        clinic_id
    )
    return result > 0

async def update_conversation_field(phone: str, field: str, value: Any, clinic_id: str = None) -> bool:
    """Update a specific field in conversation state."""
    state = await get_conversation_state(phone, clinic_id)
    state[field] = value
    return await save_conversation_state(phone, state, clinic_id)

async def set_pending_review(phone: str, appointment_id: int, clinic_id: str = None) -> bool:
    """Set pending review appointment ID."""
    return await update_conversation_field(phone, "pendingReviewAppointmentId", appointment_id, clinic_id)

async def set_pending_waitlist(phone: str, waitlist_id: int, clinic_id: str = None) -> bool:
    """Set pending waitlist ID."""
    return await update_conversation_field(phone, "pendingWaitlistId", waitlist_id, clinic_id)

async def set_booking_draft(phone: str, draft: Dict[str, Any], clinic_id: str = None) -> bool:
    """Set booking draft."""
    return await update_conversation_field(phone, "draft", draft, clinic_id)

async def set_last_options(phone: str, options: list, clinic_id: str = None) -> bool:
    """Set last shown slot options."""
    return await update_conversation_field(phone, "lastOptions", options, clinic_id)

async def set_conversation_mode(phone: str, mode: str, step: str = None, clinic_id: str = None) -> bool:
    """Set conversation mode (booking, cancelling, etc.)."""
    state = await get_conversation_state(phone, clinic_id)
    state["mode"] = mode
    if step:
        state["step"] = step
    return await save_conversation_state(phone, state, clinic_id)