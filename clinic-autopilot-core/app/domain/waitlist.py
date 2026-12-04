"""Waitlist domain logic - handles waitlist offers, claims, and auto-promotion."""
from typing import Optional, List
from datetime import datetime, date, timedelta

from app.repo.waitlist import (
    get_waitlist_entry, offer_slot_to_waitlist, claim_waitlist_offer,
    expire_waitlist_offer, get_expired_offers, find_matching_waitlist,
    set_waitlist_status, list_waiting_for_doctor_date, add_to_waitlist
)
from app.repo.appointments import create_appointment, check_slot_available
from app.repo.patients import get_patient_by_id
from app.repo.doctors import get_doctor
from app.core.middleware import get_current_clinic

async def promote_waitlist_for_slot(
    doctor_id: int,
    target_date: date,
    slot_time: str,
    clinic_id: str = None
) -> Optional[dict]:
    """Auto-promote the next waitlist patient for a freed slot."""
    # Find matching waitlist entry
    entry = await find_matching_waitlist(doctor_id, target_date, slot_time, clinic_id)
    if not entry:
        return None
    
    # Offer the slot
    offered_for = datetime.combine(target_date, datetime.strptime(slot_time, "%H:%M").time())
    success = await offer_slot_to_waitlist(entry.id, offered_for, clinic_id=clinic_id)
    
    if success:
        entry = await get_waitlist_entry(entry.id, clinic_id)
        return {
            "waitlist_id": entry.id,
            "patient_name": entry.patient_name,
            "patient_phone": entry.patient_phone,
            "doctor_name": entry.doctor_name,
            "offered_for": entry.offered_for,
            "offered_until": entry.offered_until,
        }
    return None

async def process_waitlist_claim(
    waitlist_id: int,
    patient_phone: str,
    clinic_id: str = None
) -> Optional[dict]:
    """Process a patient claiming a waitlist offer."""
    entry = await get_waitlist_entry(waitlist_id, clinic_id)
    if not entry or entry.status != "offered" or not entry.offered_for:
        return None
    
    # Check if offer expired
    if entry.offered_until and entry.offered_until < datetime.now():
        await expire_waitlist_offer(waitlist_id, clinic_id)
        return {"error": "expired", "message": "This offer has expired."}
    
    # Verify patient owns this waitlist entry
    patient = await get_patient_by_id(entry.patient_id, clinic_id)
    if not patient or patient.phone[-10:] != patient_phone[-10:]:
        return {"error": "unauthorized", "message": "You are not authorized to claim this offer."}
    
    # Book the appointment
    doctor = await get_doctor(entry.doctor_id, clinic_id)
    starts_at = entry.offered_for
    ends_at = starts_at + timedelta(minutes=doctor.consult_minutes if doctor else 15)
    
    # Double-check slot is still available
    available = await check_slot_available(entry.doctor_id, starts_at, ends_at, clinic_id)
    if not available:
        await set_waitlist_status(waitlist_id, "waiting", clinic_id)
        return {"error": "taken", "message": "Sorry — that slot was taken a moment before your reply. I've put you back on the list."}
    
    # Create appointment
    appointment = await create_appointment(
        doctor_id=entry.doctor_id,
        patient_id=entry.patient_id,
        starts_at=starts_at,
        ends_at=ends_at,
        status="confirmed",
        source="whatsapp",
        clinic_id=clinic_id
    )
    
    # Mark waitlist as booked
    await set_waitlist_status(waitlist_id, "booked", clinic_id)
    
    config = get_current_clinic()
    when = entry.offered_for
    return {
        "success": True,
        "appointment_id": appointment.id,
        "date": when.date().isoformat(),
        "time": when.strftime("%H:%M"),
        "doctor_name": entry.doctor_name,
        "message": f"🎉 You're confirmed! Appointment with {entry.doctor_name} on {when.date()} at {when.strftime('%H:%M')} (ID #{appointment.id})"
    }

async def process_waitlist_expiry(clinic_id: str = None) -> List[dict]:
    """Process all expired waitlist offers and cascade to next patients."""
    expired = await get_expired_offers(clinic_id)
    results = []
    
    for entry in expired:
        # Mark as expired
        await expire_waitlist_offer(entry.id, clinic_id)
        
        # Notify patient (would be done via WhatsApp handler)
        results.append({
            "waitlist_id": entry.id,
            "patient_phone": entry.patient_phone,
            "action": "expired",
            "message": f"Your waitlist offer for {entry.doctor_name} on {entry.offered_for.date()} has expired."
        })
        
        # Cascade to next patient
        if entry.offered_for:
            next_promotion = await promote_waitlist_for_slot(
                entry.doctor_id,
                entry.offered_for.date(),
                entry.offered_for.strftime("%H:%M"),
                clinic_id
            )
            if next_promotion:
                results.append({
                    "waitlist_id": next_promotion["waitlist_id"],
                    "patient_phone": next_promotion["patient_phone"],
                    "action": "cascade_offered",
                    "message": f"Cascaded offer to {next_promotion['patient_name']}"
                })
    
    return results

async def get_waitlist_position(patient_phone: str, doctor_id: int, target_date: date, clinic_id: str = None) -> Optional[int]:
    """Get a patient's position in the waitlist."""
    from app.repo.patients import get_patient_by_phone
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        return None
    
    waiting = await list_waiting_for_doctor_date(doctor_id, target_date, clinic_id=clinic_id)
    for i, entry in enumerate(waiting):
        if entry.patient_id == patient.id:
            return i + 1
    return None

async def cancel_waitlist(patient_phone: str, doctor_id: int = None, target_date: date = None, clinic_id: str = None) -> str:
    """Cancel a patient's waitlist entry."""
    from app.repo.patients import get_patient_by_phone
    from app.repo.waitlist import get_patient_waitlist_entries, cancel_waitlist_entry
    
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        return "Patient not found."
    
    entries = await get_patient_waitlist_entries(patient.id, clinic_id)
    
    if doctor_id:
        entries = [e for e in entries if e.doctor_id == doctor_id]
    if target_date:
        entries = [e for e in entries if e.preferred_date == target_date]
    
    if not entries:
        return "No matching waitlist entries found."
    
    if len(entries) > 1:
        options = "\n".join([
            f"• WL #{e.id}: Dr. {e.doctor_name} on {e.preferred_date}"
            for e in entries
        ])
        return f"You have multiple waitlist entries:\n{options}\n\nReply with the WL ID to cancel."
    
    entry = entries[0]
    success = await cancel_waitlist_entry(entry.id, clinic_id)
    
    if success:
        return f"✅ Waitlist entry WL #{entry.id} cancelled."
    return "Failed to cancel waitlist entry."

# Re-export for convenience
__all__ = [
    "promote_waitlist_for_slot",
    "process_waitlist_claim",
    "process_waitlist_expiry",
    "get_waitlist_position",
    "cancel_waitlist",
    "add_to_waitlist",  # Re-export from repo
]