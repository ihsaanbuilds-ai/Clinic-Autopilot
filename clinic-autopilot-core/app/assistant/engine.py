"""Main assistant engine - handles incoming messages and orchestrates responses."""
from typing import List, Dict, Any, Optional
from datetime import datetime, date
import logging

from app.assistant.triage import detect_red_flag, detect_urgent_request, emergency_reply
from app.assistant.intent import classify, IntentResult, Intent, Entities
from app.assistant.faq import general_faq_reply
from app.assistant.replies import *
from app.repo.conversations import (
    get_conversation_state, save_conversation_state, clear_conversation,
    set_pending_review, set_pending_waitlist, set_booking_draft,
    set_last_options, set_conversation_mode, update_conversation_field
)
from app.repo.patients import get_or_create_patient, get_patient_by_phone
from app.repo.doctors import list_doctors, get_doctor, get_clinic_working_hours
from app.domain.booking import (
    book_appointment, reschedule_appointment, cancel_appointment,
    get_patient_appointments
)
from app.domain.waitlist import (
    add_to_waitlist, process_waitlist_claim, process_waitlist_expiry,
    get_waitlist_position, cancel_waitlist
)
from app.domain.followup import handle_feedback_response
from app.domain.slots import search_slots, adjacent_slots, parse_time_input, minutes_to_time
from app.repo.escalations import (
    create_escalation, is_patient_escalated, resolve_escalation_by_phone,
    EscalationKind, EscalationPriority
)
from app.repo.reviews import get_post_consultation_by_appointment
from app.channels.whatsapp import send_whatsapp_message
from app.core.middleware import get_current_clinic
from app.core.middleware import require_clinic_id

logger = logging.getLogger(__name__)

class ConversationState:
    """Conversation state keys."""
    MODE = "mode"
    STEP = "step"
    DRAFT = "draft"
    LAST_OPTIONS = "lastOptions"
    PENDING_REVIEW = "pendingReviewAppointmentId"
    PENDING_WAITLIST = "pendingWaitlistId"

async def handle_incoming(phone: str, text: str, clinic_id: str = None) -> List[str]:
    """
    Main entry point for handling incoming WhatsApp messages.
    Returns list of reply messages to send.
    """
    if clinic_id is None:
        clinic_id = require_clinic_id()
    
    config = get_current_clinic()
    trimmed = text.strip()
    
    if not trimmed:
        return [help_message()]
    
    logger.info(f"Incoming from {phone[-10:]}: {trimmed[:50]}")
    
    # 1. Safety first - check for red flags
    red_flag = detect_red_flag(trimmed)
    if red_flag:
        patient = await get_or_create_patient(phone, clinic_id=clinic_id)
        await create_escalation(
            phone=phone,
            patient_id=patient.id,
            kind=EscalationKind.EMERGENCY,
            priority=EscalationPriority.HIGH,
            message=f"Red flag detected ({red_flag.category}): '{red_flag.matched_text}' — '{trimmed}'",
            clinic_id=clinic_id
        )
        await clear_conversation(phone, clinic_id)
        return [f"{emergency_reply(config.name)}\n\n{emergency_escalated()}"]
    
    # 2. Load conversation state
    state = await get_conversation_state(phone, clinic_id)
    patient = await get_or_create_patient(phone, clinic_id=clinic_id)
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    
    # 3. Handle pending review (post-consultation feedback)
    if state.get(ConversationState.PENDING_REVIEW):
        handled = await try_record_review(phone, state, trimmed, patient.id, clinic_id)
        if handled:
            return handled
        # Clear if not a valid rating
        await update_conversation_field(phone, ConversationState.PENDING_REVIEW, None, clinic_id)
    
    # 4. Handle pending waitlist offer
    if state.get(ConversationState.PENDING_WAITLIST):
        claimed = await try_claim_waitlist(phone, state, trimmed, clinic_id)
        if claimed:
            return claimed
    
    # 5. Handle cancellation flow
    if state.get(ConversationState.MODE) == "cancelling" and state.get(ConversationState.LAST_OPTIONS):
        handled = await try_cancel_from_list(phone, state, trimmed, clinic_id)
        if handled:
            return handled
    
    # 6. Handle booking flow
    if state.get(ConversationState.MODE) == "booking":
        handled = await continue_booking(phone, state, trimmed, patient.id, patient.name, clinic_id)
        if handled:
            return handled
    
    # 7. Check for urgent/escalation request
    if detect_urgent_request(trimmed):
        await create_escalation(
            phone=phone,
            patient_id=patient.id,
            kind=EscalationKind.OPS,
            priority=EscalationPriority.NORMAL,
            message=f"Patient requested human staff: '{trimmed}'",
            clinic_id=clinic_id
        )
        return [escalation_message()]
    
    # 8. Check for resume bot command
    if trimmed.lower() in ("resume bot", "restart bot", "start bot"):
        await resolve_escalation_by_phone(phone, clinic_id)
        await clear_conversation(phone, clinic_id)
        return ["✅ Automated scheduling resumed. How can I help you?"]
    
    # 9. Classify intent and handle fresh requests
    result = classify(trimmed, doctors)
    return await start_fresh(phone, state, result, patient.id, patient.name, clinic_id)

async def start_fresh(
    phone: str,
    state: Dict,
    result: IntentResult,
    patient_id: int,
    patient_name: Optional[str],
    clinic_id: str
) -> List[str]:
    """Handle fresh intent classification."""
    intent = result.intent
    entities = result.entities
    
    if intent == Intent.GREET:
        return [greeting()]
    
    if intent == Intent.THANKS:
        return ["You're welcome! 😊 Anything else I can help with?"]
    
    if intent in (Intent.FAQ_HOURS, Intent.FAQ_FEES, Intent.FAQ_LOCATION, 
                  Intent.FAQ_DOCTORS, Intent.FAQ_INSURANCE, Intent.FAQ_PARKING):
        return [await general_faq_reply(intent.value, clinic_id)]
    
    if intent == Intent.CANCEL:
        return await begin_cancellation(phone, patient_id, clinic_id)
    
    if intent == Intent.WAITLIST:
        return await handle_waitlist_request(phone, state, entities, patient_id, clinic_id)
    
    if intent == Intent.WAITLIST_STATUS:
        return await handle_waitlist_status(phone, patient_id, clinic_id)
    
    if intent == Intent.STATUS:
        return await show_status(phone, patient_id, clinic_id)
    
    if intent in (Intent.BOOK, Intent.AVAILABILITY):
        return await begin_or_advance_booking(phone, state, entities, patient_id, patient_name, clinic_id)
    
    if intent == Intent.CONFIRM:
        if state.get(ConversationState.LAST_OPTIONS):
            return await begin_or_advance_booking(phone, state, {}, patient_id, patient_name, clinic_id)
        return [help_message()]
    
    if intent == Intent.DENY:
        await clear_conversation(phone, clinic_id)
        return ["No problem. I'm here whenever you need me! 👍"]
    
    # Default
    return [help_message()]

# ============================================================
# BOOKING FLOW
# ============================================================

async def begin_or_advance_booking(
    phone: str,
    state: Dict,
    entities: Entities,
    patient_id: int,
    patient_name: Optional[str],
    clinic_id: str
) -> List[str]:
    """Start or continue booking flow."""
    draft = state.get(ConversationState.DRAFT, {})
    
    # Update draft with entities
    if entities.date:
        draft["date"] = entities.date
    if entities.doctor_hint:
        doctor = await find_doctor_by_hint(entities.doctor_hint, clinic_id)
        if doctor:
            draft["doctor_id"] = doctor.id
    if entities.from_min is not None:
        draft["from_min"] = entities.from_min
    if entities.to_min is not None:
        draft["to_min"] = entities.to_min
    
    # If time specified, try to book directly
    if entities.time_minutes is not None and draft.get("date") and draft.get("doctor_id"):
        slot = await find_exact_slot(
            doctor_id=draft["doctor_id"],
            date=draft["date"],
            minutes=entities.time_minutes,
            clinic_id=clinic_id
        )
        if slot:
            draft["doctor_id"] = slot.doctor_id
            draft["date"] = slot.date
            draft["minutes"] = slot.minutes
            return await finalize_booking(phone, state, slot, patient_id, entities.name or patient_name, clinic_id)
        
        # Slot taken - show alternatives
        alternatives = await adjacent_slots(
            draft["doctor_id"], draft["date"], entities.time_minutes, 3, clinic_id
        )
        if not alternatives:
            alternatives = await search_slots(limit=3, clinic_id=clinic_id)
        
        await save_conversation_state(phone, {
            **state,
            ConversationState.MODE: "booking",
            ConversationState.DRAFT: draft,
            ConversationState.LAST_OPTIONS: [slot_to_stored(s) for s in alternatives],
        }, clinic_id)
        return [slot_taken(alternatives)]
    
    # Search for available slots
    options = await search_slots(
        doctor_id=draft.get("doctor_id"),
        target_date=draft.get("date"),
        from_min=draft.get("from_min"),
        to_min=draft.get("to_min"),
        clinic_id=clinic_id
    )
    
    if not options:
        await save_conversation_state(phone, {
            **state,
            ConversationState.MODE: "booking",
            ConversationState.DRAFT: draft,
        }, clinic_id)
        return [no_slots_found()]
    
    # If name provided with request, book first option
    if entities.name and not patient_name:
        return await finalize_booking(phone, state, options[0], patient_id, entities.name, clinic_id)
    
    # Show options
    await save_conversation_state(phone, {
        **state,
        ConversationState.MODE: "booking",
        ConversationState.STEP: "time",
        ConversationState.DRAFT: draft,
        ConversationState.LAST_OPTIONS: [slot_to_stored(s) for s in options],
    }, clinic_id)
    return [slot_options(options)]

async def continue_booking(
    phone: str,
    state: Dict,
    text: str,
    patient_id: int,
    patient_name: Optional[str],
    clinic_id: str
) -> Optional[List[str]]:
    """Continue existing booking flow."""
    from app.assistant.intent import classify, Intent
    result = classify(text)
    entities = result.entities
    
    if result.intent == Intent.DENY:
        await clear_conversation(phone, clinic_id)
        return ["Okay, cancelled that. 👍"]
    
    if result.intent == Intent.CANCEL and "appointment" in text.lower():
        return await begin_cancellation(phone, patient_id, clinic_id)
    
    if result.intent in (Intent.FAQ_HOURS, Intent.FAQ_FEES, Intent.FAQ_LOCATION, Intent.FAQ_DOCTORS):
        return await start_fresh(phone, state, result, patient_id, patient_name, clinic_id)
    
    # Check if user provided name for pending slot
    draft = state.get(ConversationState.DRAFT, {})
    slot_selected = draft.get("doctor_id") and draft.get("minutes") and draft.get("date")
    
    if not patient_name and slot_selected and not entities.name and looks_like_name(text):
        slot = await hydrate_slot(draft, clinic_id)
        if slot:
            return await finalize_booking(phone, state, slot, patient_id, text.strip().title(), clinic_id)
    
    if entities.name and slot_selected:
        slot = await hydrate_slot(draft, clinic_id)
        if slot:
            return await finalize_booking(phone, state, slot, patient_id, entities.name, clinic_id)
    
    # Check if user picked an option
    picked = pick_option(state, entities)
    if picked:
        draft = {**draft, "doctor_id": picked.doctor_id, "date": picked.date, "minutes": picked.minutes}
        slot = await hydrate_slot(draft, clinic_id)
        if slot:
            effective_name = entities.name or patient_name
            if effective_name:
                return await finalize_booking(phone, state, slot, patient_id, effective_name, clinic_id)
            
            await save_conversation_state(phone, {
                **state,
                ConversationState.MODE: "booking",
                ConversationState.DRAFT: draft,
            }, clinic_id)
            return [ask_name()]
    
    # Continue with new entities
    if result.intent in (Intent.BOOK, Intent.AVAILABILITY, Intent.CONFIRM):
        return await begin_or_advance_booking(phone, state, entities, patient_id, patient_name, clinic_id)
    
    return None

async def finalize_booking(
    phone: str,
    state: Dict,
    slot: SlotOption,
    patient_id: int,
    patient_name: Optional[str],
    clinic_id: str
) -> List[str]:
    """Finalize booking with patient name."""
    if not patient_name:
        draft = state.get(ConversationState.DRAFT, {})
        draft.update({"doctor_id": slot.doctor_id, "date": slot.date, "minutes": slot.minutes})
        await save_conversation_state(phone, {
            **state,
            ConversationState.MODE: "booking",
            ConversationState.DRAFT: draft,
        }, clinic_id)
        return [ask_name()]
    
    from app.domain.booking import book_appointment as do_book
    result = await do_book(
        doctor_id=slot.doctor_id,
        target_date=date.fromisoformat(slot.date),
        minutes=slot.minutes,
        patient_phone=phone,
        patient_name=patient_name,
        clinic_id=clinic_id
    )
    
    if not result.ok:
        alternatives = await adjacent_slots(slot.doctor_id, slot.date, slot.minutes, 3, clinic_id)
        draft = {}
        await save_conversation_state(phone, {
            **state,
            ConversationState.MODE: "booking",
            ConversationState.DRAFT: draft,
            ConversationState.LAST_OPTIONS: [slot_to_stored(s) for s in alternatives],
        }, clinic_id)
        return [slot_taken(alternatives)]
    
    await clear_conversation(phone, clinic_id)
    await mark_waitlist_served(slot, patient_id, clinic_id)
    logger.info(f"Appointment booked for {phone[-10:]}: {result.appointment.id}")
    return [confirm_booking(slot, patient_name)]

# ============================================================
# WAITLIST FLOW
# ============================================================

async def handle_waitlist_request(
    phone: str,
    state: Dict,
    entities: Entities,
    patient_id: int,
    clinic_id: str
) -> List[str]:
    """Handle waitlist request."""
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    if not doctors:
        return ["No doctors are configured yet."]
    
    doctor_id = None
    if entities.doctor_hint:
        doctor = await find_doctor_by_hint(entities.doctor_hint, clinic_id)
        if doctor:
            doctor_id = doctor.id
    elif state.get(ConversationState.LAST_OPTIONS):
        doctor_id = state[ConversationState.LAST_OPTIONS][0].get("doctorId")
    else:
        doctor_id = doctors[0].id
    
    doctor = await get_doctor(doctor_id, clinic_id)
    target_date = entities.date or state.get(ConversationState.DRAFT, {}).get("date") or date.today().isoformat()
    
    from app.domain.waitlist import add_to_waitlist
    entry = await add_to_waitlist(
        patient_id=patient_id,
        doctor_id=doctor.id,
        preferred_date=date.fromisoformat(target_date),
        preferred_start_min=entities.from_min or entities.time_minutes,
        clinic_id=clinic_id
    )
    
    await clear_conversation(phone, clinic_id)
    return [waitlist_added(target_date, doctor.name)]

async def handle_waitlist_status(phone: str, patient_id: int, clinic_id: str) -> List[str]:
    """Show waitlist position."""
    from app.repo.waitlist import get_patient_waitlist_entries
    entries = await get_patient_waitlist_entries(patient_id, clinic_id)
    
    if not entries:
        return ["You're not on any waitlist. Reply *'waitlist for Dr. Name'* to join."]
    
    lines = ["📋 *Your Waitlist Entries:*\n"]
    for entry in entries:
        status_emoji = {"waiting": "⏳", "offered": "🎉", "booked": "✅", "expired": "⏰", "cancelled": "❌"}
        emoji = status_emoji.get(entry.status, "⏳")
        lines.append(
            f"{emoji} *WL #{entry.id}*: Dr. {entry.doctor_name} on {entry.preferred_date} "
            f"({entry.status})"
        )
    
    return ["\n".join(lines)]

async def try_claim_waitlist(phone: str, state: Dict, text: str, clinic_id: str) -> Optional[List[str]]:
    """Try to claim a waitlist offer."""
    waitlist_id = state.get(ConversationState.PENDING_WAITLIST)
    if not waitlist_id:
        return None
    
    result = await process_waitlist_claim(waitlist_id, phone, clinic_id)
    if not result:
        return None
    
    if "error" in result:
        if result["error"] == "expired":
            await update_conversation_field(phone, ConversationState.PENDING_WAITLIST, None, clinic_id)
            return [waitlist_expired()]
        if result["error"] == "taken":
            await update_conversation_field(phone, ConversationState.PENDING_WAITLIST, None, clinic_id)
            return [result["message"]]
        return [result["message"]]
    
    await clear_conversation(phone, clinic_id)
    return [waitlist_claimed(result["date"], result["time"], result["doctor_name"])]

# ============================================================
# CANCELLATION FLOW
# ============================================================

async def begin_cancellation(phone: str, patient_id: int, clinic_id: str) -> List[str]:
    """Start cancellation flow."""
    appointments = await get_patient_appointments(phone, clinic_id)
    
    if not appointments:
        return [cancel_no_upcoming()]
    
    await save_conversation_state(phone, {
        ConversationState.MODE: "cancelling",
        ConversationState.STEP: "pick",
        ConversationState.LAST_OPTIONS: [{"id": a.id} for a in appointments],
    }, clinic_id)
    
    return [upcoming_list(appointments)]

async def try_cancel_from_list(phone: str, state: Dict, text: str, clinic_id: str) -> Optional[List[str]]:
    """Try to cancel from listed appointments."""
    from app.assistant.intent import classify, Intent
    result = classify(text)
    entities = result.entities
    
    listed = state.get(ConversationState.LAST_OPTIONS, [])
    index = entities.option_index
    
    if index is None or index < 1 or index > len(listed):
        if result.intent == Intent.DENY:
            await clear_conversation(phone, clinic_id)
            return ["Okay, nothing cancelled. 👍"]
        return None
    
    appointment_id = listed[index - 1]["id"]
    result_msg = await cancel_appointment(phone, appointment_id, clinic_id)
    await clear_conversation(phone, clinic_id)
    return [result_msg]

# ============================================================
# STATUS
# ============================================================

async def show_status(phone: str, patient_id: int, clinic_id: str) -> List[str]:
    """Show patient's upcoming appointments."""
    appointments = await get_patient_appointments(phone, clinic_id)
    
    if not appointments:
        return ["You have no upcoming appointments. Reply *'book'* to schedule one! 😊"]
    
    lines = ["📋 *Your Upcoming Appointments:*\n"]
    for appt in appointments:
        time_str = appt.starts_at.strftime("%a, %b %d at %I:%M %p").lstrip("0")
        lines.append(f"• *ID #{appt.id}*: {time_str} with {appt.doctor_name} ({appt.status})")
    
    return ["\n".join(lines)]

# ============================================================
# REVIEWS
# ============================================================

async def try_record_review(phone: str, state: Dict, text: str, patient_id: int, clinic_id: str) -> Optional[List[str]]:
    """Record post-consultation review."""
    from app.assistant.followup import handle_feedback_response
    result = await handle_feedback_response(phone, text, clinic_id)
    if result:
        await update_conversation_field(phone, ConversationState.PENDING_REVIEW, None, clinic_id)
        return [result]
    return None

# ============================================================
# HELPER FUNCTIONS
# ============================================================

async def find_doctor_by_hint(hint: str, clinic_id: str) -> Optional[Any]:
    """Find doctor by name or specialty hint."""
    from app.repo.doctors import list_doctors
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    hint_lower = hint.lower().replace("dr.", "").replace("dr", "").strip()
    
    for doctor in doctors:
        if hint_lower in doctor.name.lower() or hint_lower in doctor.specialty.lower():
            return doctor
    return None

async def find_exact_slot(doctor_id: int, date: str, minutes: int, clinic_id: str) -> Optional[SlotOption]:
    """Find exact matching slot."""
    slots = await search_slots(
        doctor_id=doctor_id,
        target_date=date.fromisoformat(date),
        from_min=minutes,
        to_min=minutes + 1,
        limit=1,
        clinic_id=clinic_id
    )
    return slots[0] if slots else None

async def hydrate_slot(draft: Dict, clinic_id: str) -> Optional[SlotOption]:
    """Build full SlotOption from stored draft."""
    if not draft.get("doctor_id") or not draft.get("date") or draft.get("minutes") is None:
        return None
    
    doctor = await get_doctor(draft["doctor_id"], clinic_id)
    if not doctor:
        return None
    
    from datetime import datetime, timedelta
    target_date = date.fromisoformat(draft["date"])
    minutes = draft["minutes"]
    
    starts_at = datetime.combine(target_date, datetime.min.time()) + timedelta(minutes=minutes)
    ends_at = starts_at + timedelta(minutes=doctor.consult_minutes)
    
    return SlotOption(
        doctor_id=doctor.id,
        doctor_name=doctor.name,
        specialty=doctor.specialty,
        fee_paise=doctor.fee_paise,
        date=draft["date"],
        minutes=minutes,
        starts_at=starts_at,
        ends_at=ends_at,
    )

def slot_to_stored(slot: SlotOption) -> Dict:
    """Convert SlotOption to stored format."""
    return {
        "doctorId": slot.doctor_id,
        "date": slot.date,
        "minutes": slot.minutes,
    }

def pick_option(state: Dict, entities: Entities) -> Optional[Dict]:
    """Pick slot option from user selection."""
    options = state.get(ConversationState.LAST_OPTIONS, [])
    if not options:
        return None
    
    if entities.option_index is not None:
        idx = entities.option_index - 1
        if 0 <= idx < len(options):
            return options[idx]
    
    if entities.time_minutes is not None:
        for opt in options:
            if opt.get("minutes") == entities.time_minutes:
                return opt
    
    return None

def looks_like_name(text: str) -> bool:
    """Heuristic: is this just a name?"""
    value = text.strip()
    if len(value) < 2 or len(value) > 40:
        return False
    if any(c.isdigit() for c in value):
        return False
    if not all(c.isalpha() or c.isspace() or c in ".'-" for c in value):
        return False
    if len(value.split()) > 4:
        return False
    # Not a command
    commands = {"today", "tomorrow", "morning", "afternoon", "evening", "am", "pm", "slot", "book", 
                "appointment", "doctor", "cancel", "yes", "no", "ok", "hi", "hello", "thanks"}
    return value.lower() not in commands

async def mark_waitlist_served(slot: SlotOption, patient_id: int, clinic_id: str):
    """Mark waitlist entry as served if patient booked that slot."""
    from app.repo.waitlist import list_waiting_for_doctor_date, set_waitlist_status
    from app.domain.models import WaitlistStatus
    
    waiting = await list_waiting_for_doctor_date(
        slot.doctor_id, date.fromisoformat(slot.date), clinic_id=clinic_id
    )
    for entry in waiting:
        if entry.patient_id == patient_id:
            await set_waitlist_status(entry.id, WaitlistStatus.BOOKED, clinic_id)
            break