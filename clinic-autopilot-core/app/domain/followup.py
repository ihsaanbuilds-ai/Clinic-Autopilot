"""Post-consultation follow-up engine - handles recovery check-ins and Google reviews."""
from typing import Dict, Any, Optional
from datetime import datetime, date, timedelta

from app.repo.appointments import list_awaiting_followup, mark_followed_up
from app.repo.reviews import (
    create_post_consultation, get_post_consultation_by_appointment,
    mark_followup_sent, record_feedback
)
from app.repo.escalations import log_feedback_escalation
from app.core.middleware import get_current_clinic
from app.channels.whatsapp import send_whatsapp_message

VALID_SCORES = {"1", "2", "3", "4", "5"}

async def dispatch_followups(days_ago: int = 2, clinic_id: str = None) -> Dict[str, int]:
    """Send post-consultation follow-ups for appointments from N days ago."""
    config = get_current_clinic()
    if not config.followup_enabled:
        return {"targeted": 0, "sent": 0, "errors": 0}
    
    # Get appointments needing follow-up
    appointments = await list_awaiting_followup(days_ago, clinic_id)
    
    sent = 0
    errors = 0
    
    for appt in appointments:
        # Create post-consultation record
        pc = await create_post_consultation(
            appointment_id=appt["id"],
            patient_phone=appt["patient_phone"],
            patient_name=appt["patient_name"],
            consultation_date=appt["starts_at"].date(),
            clinic_id=clinic_id
        )
        
        # Send follow-up message
        message = build_followup_message(appt, config)
        success = await send_whatsapp_message(
            appt["patient_phone"],
            message,
            clinic_id=clinic_id
        )
        
        if success:
            await mark_followup_sent(pc.id, clinic_id)
            await mark_followed_up(appt["id"], clinic_id)
            sent += 1
        else:
            errors += 1
    
    return {"targeted": len(appointments), "sent": sent, "errors": errors}

def build_followup_message(appt: Dict, config) -> str:
    """Build post-consultation follow-up message."""
    return (
        f"👋 Hello {appt['patient_name']},\n\n"
        f"This is *{config.name}* checking in after your visit with "
        f"*{appt['doctor_name']}* on *{appt['starts_at'].strftime('%A, %B %d')}*.\n\n"
        f"How are you feeling today? Please reply with a rating from *1 to 5*:\n"
        f"• *5* - Feeling great / Fully recovered\n"
        f"• *4* - Much better\n"
        f"• *3* - About the same\n"
        f"• *1-2* - Still unwell / Need a follow-up\n\n"
        f"Your feedback helps us improve! 🙏"
    )

async def handle_feedback_response(phone: str, text: str, clinic_id: str = None) -> Optional[str]:
    """Process patient's 1-5 feedback response."""
    clean = text.strip()
    if clean not in VALID_SCORES:
        return None
    
    score = int(clean)
    
    # Find the pending post-consultation for this patient
    from app.repo.base import fetch_one
    pc_row = await fetch_one(
        """
        SELECT pc.* FROM post_consultations pc
        JOIN appointments a ON pc.appointment_id = a.id
        JOIN patients p ON a.patient_id = p.id
        WHERE p.phone LIKE :phone
        AND pc.status = 'sent'
        ORDER BY pc.id DESC LIMIT 1
        """,
        {"phone": f"%{phone[-10:]}%"},
        clinic_id
    )
    
    if not pc_row:
        return None
    
    # Record feedback
    await record_feedback(pc_row["id"], score, clinic_id)
    
    # Handle based on score
    config = get_current_clinic()
    
    if score <= 3:
        # Negative feedback - escalate to staff
        await log_feedback_escalation(
            phone=phone,
            patient_name=pc_row["patient_name"],
            rating=score,
            appointment_id=pc_row["appointment_id"],
            clinic_id=clinic_id
        )
        
        return (
            f"Thank you for sharing your feedback, {pc_row['patient_name']}.\n\n"
            f"I've noted your rating of {score}/5 and our team will follow up with you "
            f"personally to address any concerns.\n\n"
            f"If you'd like to speak with someone now, reply *'Speak to staff'*."
        )
    
    # Positive feedback (4-5) - offer Google review
    if score >= 4 and config.google_review_url:
        return (
            f"Thank you for the {score}-star rating, {pc_row['patient_name']}! 😊\n\n"
            f"We'd love for you to share your experience publicly. "
            f"It helps other patients find quality care.\n\n"
            f"👉 Leave a Google Review: {config.google_review_url}\n\n"
            f"(No pressure — only if you'd like to!)"
        )
    
    return (
        f"Thank you for your feedback, {pc_row['patient_name']}.\n\n"
        f"If you need a follow-up appointment or have any questions, "
        f"just reply *'Speak to staff'* anytime."
    )

async def get_followup_stats(clinic_id: str = None) -> Dict[str, Any]:
    """Get follow-up statistics."""
    from app.repo.reviews import get_review_stats
    return await get_review_stats(clinic_id)