"""Pre-formatted WhatsApp message templates for consistent communication."""
from app.domain.models import SlotOption
from app.core.middleware import get_current_clinic
from datetime import datetime

def greeting() -> str:
    """Initial greeting message."""
    config = get_current_clinic()
    return (
        f"👋 Hello! Welcome to *{config.name}*.\n\n"
        f"I'm your AI receptionist. I can help you:\n"
        f"• 📅 *Book* an appointment\n"
        f"• 🔄 *Reschedule* or *cancel* existing booking\n"
        f"• ⏳ Join the *waitlist* for full slots\n"
        f"• ❓ Answer questions about hours, fees, doctors\n\n"
        f"How can I assist you today? 😊"
    )

def help_message() -> str:
    """Help/fallback message."""
    return (
        f"🤔 I didn't quite understand that. Here's what I can help with:\n\n"
        f"• *\"Book appointment\"* - Schedule a new visit\n"
        f"• *\"Cancel my appointment\"* - Cancel existing booking\n"
        f"• *\"Reschedule to tomorrow 10am\"* - Change appointment time\n"
        f"• *\"Waitlist for Dr. Sharma\"* - Join waitlist\n"
        f"• *\"What are your hours?\"* - Clinic timings\n"
        f"• *\"How much is the fee?\"* - Consultation charges\n"
        f"• *\"Speak to staff\"* - Talk to human receptionist\n\n"
        f"Just type what you need! 😊"
    )

def ask_name() -> str:
    """Ask for patient name during booking."""
    return "📝 What's the patient's name?"

def slot_options(slots: list[SlotOption]) -> str:
    """Format available slots as numbered options."""
    if not slots:
        return no_slots_found()
    
    lines = ["🗓️ *Available Slots:*\n"]
    for i, slot in enumerate(slots, 1):
        time_str = slot.starts_at.strftime("%I:%M %p").lstrip("0")
        date_str = slot.starts_at.strftime("%a, %b %d")
        fee = slot.fee_paise / 100
        lines.append(
            f"{i}. *{date_str}* at *{time_str}*\n"
            f"   👨‍⚕️ {slot.doctor_name} ({slot.specialty}) | 💰 ₹{fee:,.0f}"
        )
    
    lines.append("\n👆 Reply with the *number* (1, 2, 3...) to choose, or tell me your preferred time.")
    return "\n".join(lines)

def no_slots_found() -> str:
    """No available slots message."""
    config = get_current_clinic()
    return (
        f"😔 No available slots found for your criteria.\n\n"
        f"Would you like to:\n"
        f"• Try a different date?\n"
        f"• Join the *waitlist* for cancellations?\n"
        f"• *Speak to staff* for other options?"
    )

def slot_taken(alternatives: list[SlotOption]) -> str:
    """Slot already booked, show alternatives."""
    if not alternatives:
        return "⚠ That slot is no longer available. Please choose another time or join the waitlist."
    
    lines = ["⚠ That slot was just booked. Here are the closest alternatives:\n"]
    for i, slot in enumerate(alternatives, 1):
        time_str = slot.starts_at.strftime("%I:%M %p").lstrip("0")
        date_str = slot.starts_at.strftime("%a, %b %d")
        lines.append(f"{i}. {date_str} at {time_str} with {slot.doctor_name}")
    
    lines.append("\nReply with a number or your preferred time.")
    return "\n".join(lines)

def confirm_booking(slot: SlotOption, patient_name: str) -> str:
    """Appointment confirmation message."""
    config = get_current_clinic()
    time_str = slot.starts_at.strftime("%I:%M %p").lstrip("0")
    date_str = slot.starts_at.strftime("%A, %B %d")
    fee = slot.fee_paise / 100
    
    return (
        f"✅ *Appointment Confirmed!*\n\n"
        f"👤 Patient: *{patient_name}*\n"
        f"👨‍⚕️ Doctor: *{slot.doctor_name}* ({slot.specialty})\n"
        f"📅 Date: *{date_str}*\n"
        f"⏰ Time: *{time_str}*\n"
        f"💰 Fee: ₹{fee:,.0f}\n"
        f"🏥 Clinic: *{config.name}*\n\n"
        f"📋 *Important:*\n"
        f"• Please arrive 10 minutes early\n"
        f"• Bring any previous records/prescriptions\n"
        f"• Reply *'cancel <ID>'* if you need to cancel\n"
        f"• Reply *'Speak to staff'* for any questions\n\n"
        f"See you soon! 😊"
    )

def cancelled_appointment(date: str, time: str, doctor_name: str) -> str:
    """Appointment cancelled confirmation."""
    return (
        f"❌ *Appointment Cancelled*\n\n"
        f"Your appointment with *{doctor_name}* on *{date}* at *{time}* has been cancelled.\n\n"
        f"Need to book a new time? Just reply *'book'*! 😊"
    )

def cancel_no_upcoming() -> str:
    """No appointment to cancel."""
    return "You don't have any upcoming appointments to cancel. Reply *'book'* to schedule a new one."

def upcoming_list(appointments: list) -> str:
    """Format upcoming appointments for cancellation."""
    if not appointments:
        return cancel_no_upcoming()
    
    lines = ["📋 *Your Upcoming Appointments:*\n"]
    for appt in appointments:
        time_str = appt.starts_at.strftime("%a, %b %d at %I:%M %p").lstrip("0")
        lines.append(f"• *ID #{appt.id}*: {time_str} with {appt.doctor_name}")
    
    lines.append("\nReply with *cancel <ID>* to cancel (e.g., *cancel 123*).")
    return "\n".join(lines)

def waitlist_added(date: str, doctor_name: str) -> str:
    """Waitlist confirmation."""
    return (
        f"⏳ *Added to Waitlist!*\n\n"
        f"You're on the priority list for *{doctor_name}* on *{date}*.\n\n"
        f"If a slot opens up, I'll message you immediately with an offer.\n"
        f"You'll have 30 minutes to confirm.\n\n"
        f"Reply *'Speak to staff'* if you have questions."
    )

def waitlist_offer(slot_info: dict, ttl_minutes: int = 30) -> str:
    """Waitlist slot offer message."""
    return (
        f"🎉 *Slot Available!*\n\n"
        f"A slot just opened up:\n"
        f"📅 Date: *{slot_info['date']}*\n"
        f"⏰ Time: *{slot_info['minutes']}*\n"
        f"👨‍⚕️ Doctor: *{slot_info['doctorName']}*\n\n"
        f"⏱️ *Reply *'book'* or *'yes'* within {ttl_minutes} minutes to claim!*\n"
        f"Or reply *'no'* to pass to the next person."
    )

def waitlist_claimed(date: str, time: str, doctor_name: str) -> str:
    """Waitlist claim confirmation."""
    return (
        f"✅ *Waitlist Confirmed!*\n\n"
        f"You're booked with *{doctor_name}* on *{date}* at *{time}*.\n\n"
        f"Please arrive 10 minutes early. See you soon! 😊"
    )

def waitlist_expired() -> str:
    """Waitlist offer expired."""
    return (
        f"⏰ *Offer Expired*\n\n"
        f"The waitlist offer has expired as we didn't receive a response in time.\n"
        f"The slot has been offered to the next person on the list.\n\n"
        f"You're still on the waitlist for future cancellations."
    )

def review_thanks_public(google_url: str) -> str:
    """Positive review - route to Google."""
    return (
        f"🌟 Thank you for the 5-star rating!\n\n"
        f"We'd love for you to share your experience publicly:\n"
        f"👉 {google_url}\n\n"
        f"Your review helps other patients find quality care! 🙏"
    )

def review_thanks_private() -> str:
    """Negative/neutral review - private thanks."""
    return (
        f"Thank you for your feedback! 🙏\n\n"
        f"Our team has been notified and will follow up if needed.\n"
        f"If you'd like to speak with someone, reply *'Speak to staff'* anytime."
    )

def escalation_message() -> str:
    """AI paused, staff notified."""
    return (
        f"👥 *Connecting you with our team...*\n\n"
        f"I've paused the AI and forwarded your conversation to our clinic staff.\n"
        f"A team member will reach out shortly via this chat.\n\n"
        f"*(Reply *'resume bot'* anytime to reactivate automated scheduling)*"
    )

def emergency_escalated() -> str:
    """Emergency escalation notice."""
    return (
        f"⚠️ *Emergency Detected*\n\n"
        f"Your message has been flagged for immediate medical review.\n"
        f"Our clinic team has been alerted and will contact you urgently.\n\n"
        f"Please call *108 (Ambulance)* or go to the nearest ER if this is a medical emergency."
    )

def followup_checkin(doctor_name: str) -> str:
    """Post-consultation follow-up message."""
    return (
        f"👋 Hello!\n\n"
        f"This is your clinic checking in after your visit with *{doctor_name}*.\n\n"
        f"How are you feeling today? Please reply with a rating from *1 to 5*:\n"
        f"• *5* - Feeling great / Fully recovered\n"
        f"• *4* - Much better\n"
        f"• *3* - About the same\n"
        f"• *1-2* - Still unwell / Need a follow-up\n\n"
        f"Your feedback helps us improve! 🙏"
    )

def morning_briefing(appointments: list, date: str) -> str:
    """Doctor morning briefing."""
    if not appointments:
        return f"☀️ *Good morning!* No appointments scheduled for *{date}*. Enjoy your day! 😊"
    
    lines = [f"☀️ *Good morning! Here's your schedule for {date}:*\n"]
    for i, appt in enumerate(appointments, 1):
        time_str = appt.starts_at.strftime("%I:%M %p").lstrip("0")
        lines.append(f"{i}. {time_str} - {appt.patient_name} ({appt.patient_phone})")
    
    lines.append(f"\nTotal: {len(appointments)} appointments.")
    return "\n".join(lines)

def booking_prompt() -> str:
    """Prompt to start booking."""
    return "📅 What date would you like? (e.g., *tomorrow*, *Friday*, *25/12/2024*)"

def time_prompt() -> str:
    """Prompt for time selection."""
    return "⏰ What time works for you? (e.g., *10am*, *2:30pm*, *14:30*)"

def doctor_prompt() -> str:
    """Prompt for doctor selection."""
    return "👨‍⚕️ Which doctor? (e.g., *Dr. Sharma*, *cardiologist*, or *any available*)"