"""Reminders domain logic - handles 24h and 2h appointment reminders."""
from typing import List, Dict, Any
from datetime import datetime, timedelta

from app.repo.appointments import (
    list_appointments_for_date, get_appointments_for_doctor_date
)
from app.repo.patients import get_patient_by_id
from app.core.middleware import get_current_clinic
from app.channels.whatsapp import send_whatsapp_message

async def dispatch_24h_reminders(clinic_id: str = None) -> Dict[str, int]:
    """Send 24-hour advance reminders for tomorrow's appointments."""
    config = get_current_clinic()
    if not config.reminder_24h_enabled:
        return {"sent": 0, "skipped": 0, "errors": 0}
    
    tomorrow = (datetime.now() + timedelta(days=1)).date()
    
    # Get all confirmed appointments for tomorrow
    appointments = await list_appointments_for_date(
        tomorrow,
        clinic_id=clinic_id,
        status_filter=["confirmed", "booked"]
    )
    
    sent = 0
    errors = 0
    
    for appt in appointments:
        # Check if reminder already sent
        if appt.status == "confirmed":  # Could add reminder_sent flag
            patient = await get_patient_by_id(appt.patient_id, clinic_id)
            if patient:
                message = build_24h_reminder(appt, patient, config)
                success = await send_whatsapp_message(
                    patient.phone,
                    message,
                    clinic_id=clinic_id
                )
                if success:
                    sent += 1
                    # Mark reminder as sent (could add column to appointments)
                    # await mark_reminder_sent(appt.id, "24h", clinic_id)
                else:
                    errors += 1
    
    return {"sent": sent, "skipped": len(appointments) - sent - errors, "errors": errors}

async def dispatch_2h_reminders(clinic_id: str = None) -> Dict[str, int]:
    """Send 2-hour same-day reminders for upcoming appointments."""
    config = get_current_clinic()
    if not config.reminder_2h_enabled:
        return {"sent": 0, "skipped": 0, "errors": 0}
    
    now = datetime.now()
    two_hours_later = now + timedelta(hours=2)
    
    # Get appointments starting in the next 2 hours
    # This would need a more specific query
    from app.repo.base import fetch_all
    rows = await fetch_all(
        """
        SELECT a.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
        FROM appointments a
        JOIN patients p ON a.patient_id = p.id
        JOIN doctors d ON a.doctor_id = d.id
        WHERE a.starts_at >= :now
        AND a.starts_at <= :two_hours_later
        AND a.status IN ('confirmed', 'booked')
        """,
        {"now": now, "two_hours_later": two_hours_later},
        clinic_id
    )
    
    sent = 0
    errors = 0
    
    for row in rows:
        message = build_2h_reminder(row, config)
        success = await send_whatsapp_message(
            row["patient_phone"],
            message,
            clinic_id=clinic_id
        )
        if success:
            sent += 1
        else:
            errors += 1
    
    return {"sent": sent, "skipped": len(rows) - sent - errors, "errors": errors}

def build_24h_reminder(appt, patient, config) -> str:
    """Build 24-hour reminder message."""
    time_str = appt.starts_at.strftime("%I:%M %p").lstrip("0")
    date_str = appt.starts_at.strftime("%A, %B %d")
    
    return (
        f"👋 Hi {patient.name or 'there'},\n\n"
        f"This is a reminder from *{config.name}* about your appointment:\n\n"
        f"📅 *Date:* {date_str}\n"
        f"⏰ *Time:* {time_str}\n"
        f"👨‍⚕️ *Doctor:* {appt.doctor_name}\n\n"
        f"Please reply:\n"
        f"1️⃣ *Confirm* - I'll be there\n"
        f"2️⃣ *Cancel* - I can't make it\n\n"
        f"Or reply *'Speak to staff'* if you need help."
    )

def build_2h_reminder(appt, config) -> str:
    """Build 2-hour reminder message."""
    time_str = appt["starts_at"].strftime("%I:%M %p").lstrip("0")
    
    return (
        f"⏰ *Reminder from {config.name}*\n\n"
        f"Your appointment with *{appt['doctor_name']}* is in 2 hours!\n\n"
        f"⏰ Time: {time_str}\n"
        f"📍 Please arrive 10 minutes early.\n\n"
        f"Need to cancel or reschedule? Reply *'Speak to staff'* or call us.\n\n"
        f"See you soon! 😊"
    )

async def handle_reminder_reply(phone: str, text: str, clinic_id: str = None) -> str:
    """Handle patient reply to reminder (1=confirm, 2=cancel)."""
    clean = text.strip().lower()
    
    if clean in ("1", "confirm", "yes", "y", "haan", "ok"):
        return "✅ Thanks for confirming! We'll see you at your appointment. Reply *'Speak to staff'* if anything changes."
    
    if clean in ("2", "cancel", "no", "n", "nahi"):
        # Find the appointment and cancel it
        from app.domain.booking import cancel_appointment
        result = await cancel_appointment(phone, clinic_id=clinic_id)
        return result + "\n\nYour appointment has been cancelled. Reply *'book'* to schedule a new one."
    
    return None  # Not a reminder reply