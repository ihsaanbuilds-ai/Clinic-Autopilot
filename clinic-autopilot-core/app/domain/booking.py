"""Booking domain logic - handles appointment booking flow."""
from typing import Optional, Tuple, Dict, Any
from datetime import datetime, date, time
from dataclasses import dataclass

from app.repo.patients import get_or_create_patient
from app.repo.doctors import get_doctor
from app.repo.appointments import (
    create_appointment, check_slot_available, list_upcoming_for_patient
)
from app.repo.waitlist import add_to_waitlist
from app.repo.settings import is_date_blocked
from app.domain.slots import parse_time_input, minutes_to_time
from app.core.middleware import get_current_clinic

@dataclass
class BookingResult:
    ok: bool
    message: str
    appointment: Optional[Any] = None
    waitlist_id: Optional[int] = None

async def book_appointment(
    doctor_id: int,
    target_date: date,
    minutes: int,
    patient_phone: str,
    patient_name: str,
    clinic_id: str = None
) -> BookingResult:
    """Book an appointment for a patient."""
    config = get_current_clinic()
    
    # Validate time slot
    time_str = minutes_to_time(minutes)
    if not config.is_time_slot_valid(time_str):
        return BookingResult(
            ok=False,
            message=f"⚠ {time_str} is outside clinic working hours."
        )
    
    # Check if date is blocked
    blocked, reason = await is_date_blocked(doctor_id, target_date.isoformat(), clinic_id)
    if blocked:
        return BookingResult(
            ok=False,
            message=f"⚠ Cannot book for *{target_date}*: {reason}"
        )
    
    # Check if slot is in the past
    slot_dt = datetime.combine(target_date, time(minutes // 60, minutes % 60))
    if slot_dt <= datetime.now():
        return BookingResult(
            ok=False,
            message=f"⚠ Slot {time_str} has already passed for today. Please choose an upcoming time."
        )
    
    # Get or create patient
    patient = await get_or_create_patient(patient_phone, patient_name, clinic_id)
    
    # Check for existing appointment on same date with same doctor
    existing = await list_upcoming_for_patient(patient.id, clinic_id)
    same_day = [a for a in existing if a.doctor_id == doctor_id and a.starts_at.date() == target_date]
    if same_day:
        appt = same_day[0]
        return BookingResult(
            ok=False,
            message=(
                f"ℹ You already have a confirmed appointment on *{target_date}* "
                f"at *{appt.starts_at.strftime('%H:%M')}* (ID #{appt.id}). "
                f"To change your time, reply with: *'Reschedule to {time_str}'*."
            )
        )
    
    # Check slot availability
    starts_at = slot_dt
    ends_at = slot_dt
    doctor = await get_doctor(doctor_id, clinic_id)
    if doctor:
        ends_at += timedelta(minutes=doctor.consult_minutes)
    else:
        ends_at += timedelta(minutes=15)
    
    available = await check_slot_available(doctor_id, starts_at, ends_at, clinic_id)
    if not available:
        # Add to waitlist
        waitlist_entry = await add_to_waitlist(
            patient_id=patient.id,
            doctor_id=doctor_id,
            preferred_date=target_date,
            preferred_start_min=minutes,
            clinic_id=clinic_id
        )
        
        alternatives = await find_alternatives(doctor_id, target_date, minutes, clinic_id)
        alt_text = f" Closest available slots: *{', '.join(alternatives)}*." if alternatives else ""
        
        return BookingResult(
            ok=False,
            message=(
                f"⚠ Slot *{time_str}* on *{target_date}* is fully booked.{alt_text}\n\n"
                f"You are placed on the priority waitlist (WL #{waitlist_entry.id}). "
                f"If someone cancels, this slot will be offered to you."
            ),
            waitlist_id=waitlist_entry.id
        )
    
    # Book the appointment
    try:
        appointment = await create_appointment(
            doctor_id=doctor_id,
            patient_id=patient.id,
            starts_at=starts_at,
            ends_at=ends_at,
            status="confirmed",
            source="whatsapp",
            clinic_id=clinic_id
        )
        
        doctor_name = doctor.name if doctor else config.name
        return BookingResult(
            ok=True,
            message=(
                f"✅ Appointment confirmed for *{patient_name}* on *{target_date}* "
                f"at *{time_str}* with {doctor_name} (ID #{appointment.id})."
            ),
            appointment=appointment
        )
    except Exception as e:
        # Handle unique constraint violation (race condition)
        if "appointments_no_double_booking" in str(e):
            waitlist_entry = await add_to_waitlist(
                patient_id=patient.id,
                doctor_id=doctor_id,
                preferred_date=target_date,
                preferred_start_min=minutes,
                clinic_id=clinic_id
            )
            return BookingResult(
                ok=False,
                message=(
                    f"⚠ Slot *{time_str}* on *{target_date}* was just booked by someone else.\n\n"
                    f"You are placed on the priority waitlist (WL #{waitlist_entry.id})."
                ),
                waitlist_id=waitlist_entry.id
            )
        raise

async def find_alternatives(
    doctor_id: int,
    target_date: date,
    requested_minutes: int,
    clinic_id: str = None
) -> List[str]:
    """Find alternative available slots near the requested time."""
    from app.domain.slots import adjacent_slots
    slots = await adjacent_slots(doctor_id, target_date, requested_minutes, limit=3, clinic_id=clinic_id)
    return [minutes_to_time(s.minutes) for s in slots]

async def reschedule_appointment(
    patient_phone: str,
    target_date: date,
    time_str: str,
    clinic_id: str = None
) -> Tuple[bool, str]:
    """Reschedule a patient's appointment."""
    patient = await get_or_create_patient(patient_phone, clinic_id=clinic_id)
    upcoming = await list_upcoming_for_patient(patient.id, clinic_id)
    
    if not upcoming:
        return False, "You have no upcoming appointment to reschedule. You can book a new one directly."
    
    target_appt = upcoming[0]
    doctor_id = target_appt.doctor_id
    
    # Check if date is blocked
    blocked, reason = await is_date_blocked(doctor_id, target_date.isoformat(), clinic_id)
    if blocked:
        return False, f"⚠ Cannot reschedule to *{target_date}*: {reason}"
    
    # Parse time
    minutes = parse_time_input(time_str)
    if minutes is None:
        return False, f"⚠ '{time_str}' is outside clinic working hours."
    
    # Check availability
    starts_at = datetime.combine(target_date, time(minutes // 60, minutes % 60))
    doctor = await get_doctor(doctor_id, clinic_id)
    ends_at = starts_at + timedelta(minutes=doctor.consult_minutes if doctor else 15)
    
    available = await check_slot_available(doctor_id, starts_at, ends_at, clinic_id)
    if not available:
        alternatives = await find_alternatives(doctor_id, target_date, minutes, clinic_id)
        alt_text = f" Open slots: {', '.join(alternatives)}" if alternatives else " No slots open."
        return False, f"⚠ Cannot reschedule to {time_str} on {target_date} (already booked).{alt_text}"
    
    # Reschedule
    from app.repo.appointments import reschedule_appointment as repo_reschedule
    success = await repo_reschedule(target_appt.id, starts_at, ends_at, clinic_id)
    
    if not success:
        return False, f"⚠ {time_str} on {target_date} just became unavailable. Please pick another slot."
    
    doctor_name = target_appt.doctor_name or "the doctor"
    return True, f"🔄 Appointment #{target_appt.id} successfully rescheduled to *{target_date}* at *{time_str}*."

async def cancel_appointment(
    patient_phone: str,
    appointment_id: int = None,
    clinic_id: str = None
) -> str:
    """Cancel a patient's appointment."""
    patient = await get_or_create_patient(patient_phone, clinic_id=clinic_id)
    upcoming = await list_upcoming_for_patient(patient.id, clinic_id)
    
    if not upcoming:
        return "You have no active upcoming appointments to cancel."
    
    if appointment_id:
        target = next((a for a in upcoming if a.id == appointment_id), None)
        if not target:
            return f"No active appointment found with ID #{appointment_id}."
    elif len(upcoming) > 1:
        options = "\n".join([f"• ID #{a.id}: {a.starts_at.strftime('%Y-%m-%d %H:%M')}" for a in upcoming])
        return (
            f"You have multiple upcoming appointments:\n{options}\n\n"
            f"Please reply with the exact ID to cancel, e.g.: *'cancel {upcoming[0].id}'*"
        )
    else:
        target = upcoming[0]
    
    from app.repo.appointments import cancel_appointment as repo_cancel
    await repo_cancel(target.id, "patient_request", clinic_id)
    
    # Check for waitlist promotion
    from app.domain.waitlist import promote_waitlist_for_slot
    await promote_waitlist_for_slot(
        target.doctor_id,
        target.starts_at.date(),
        target.starts_at.strftime("%H:%M"),
        clinic_id
    )
    
    return f"❌ Your appointment #{target.id} on *{target.starts_at.strftime('%Y-%m-%d %H:%M')}* has been cancelled."

async def get_patient_appointments(patient_phone: str, clinic_id: str = None) -> list:
    """Get all upcoming appointments for a patient."""
    patient = await get_or_create_patient(patient_phone, clinic_id=clinic_id)
    return await list_upcoming_for_patient(patient.id, clinic_id)