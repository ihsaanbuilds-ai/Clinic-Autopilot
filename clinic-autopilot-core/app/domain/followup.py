"""Post-consultation follow-up engine - handles recovery check-ins and Google reviews."""
from typing import Dict, Any, Optional, List
from datetime import datetime, date, timedelta
from dataclasses import dataclass

from app.repo.appointments import list_awaiting_followup, mark_followed_up
from app.repo.reviews import (
    create_post_consultation, get_post_consultation_by_appointment,
    mark_followup_sent, record_feedback
)
from app.repo.escalations import log_feedback_escalation
from app.repo.patients import get_patient_by_phone
from app.core.middleware import get_current_clinic
from app.channels.whatsapp import send_whatsapp_message
from app.core.constants import TRANSLATIONS, SUPPORTED_LANGUAGES, FOLLOWUP_TEMPLATES

VALID_SCORES = {"1", "2", "3", "4", "5"}

# Multi-language follow-up message templates
FOLLOWUP_TEMPLATES = {
    "en": {
        "greeting": "👋 Hello {name},\n\nThis is *{clinic}* checking in after your visit with *{doctor}* on *{date}*.\n\nHow are you feeling today? Please reply with a rating from *1 to 5*:\n• *5* - Feeling great / Fully recovered\n• *4* - Much better\n• *3* - About the same\n• *1-2* - Still unwell / Need a follow-up\n\nYour feedback helps us improve! 🙏",
        "reminder": "👋 Hi {name}, just checking in — how are you feeling after your visit with *{doctor}* on *{date}*? Please reply *1-5* so we know how you're doing. 🙏",
        "thank_you_negative": "Thank you for sharing your feedback, {name}.\n\nI've noted your rating of {score}/5 and our team will follow up with you personally to address any concerns.\n\nIf you'd like to speak with someone now, reply *'Speak to staff'*.",
        "thank_you_positive_with_review": "Thank you for the {score}-star rating, {name}! 😊\n\nWe'd love for you to share your experience publicly. It helps other patients find quality care.\n\n👉 Leave a Google Review: {review_url}\n\n(No pressure — only if you'd like to!)",
        "thank_you_positive_no_review": "Thank you for your feedback, {name}.\n\nIf you need a follow-up appointment or have any questions, just reply *'Speak to staff'* anytime.",
        "thank_you_after_review": "Thank you for leaving a review, {name}! 🌟 Your feedback helps other patients find great care. We truly appreciate it! 🙏",
        "reminder_subject": "Quick check-in: How are you feeling?"
    },
    "hi": {
        "greeting": "👋 नमस्ते {name},\n\nयह *{clinic}* की तरफ से *{doctor}* के साथ *{date}* की मुलाकात के बाद हाल-चाल जानने के लिए संदेश है।\n\nआज आप कैसा महसूस कर रहे हैं? कृपया *1 से 5* तक रेटिंग दें:\n• *5* - बहुत अच्छा / पूरी तरह ठीक\n• *4* - काफी बेहतर\n• *3* - वैसा ही\n• *1-2* - अभी भी ठीक नहीं / फॉलो-अप चाहिए\n\nआपका फीडबैक हमें बेहतर बनाने में मदद करता है! 🙏",
        "reminder": "👋 नमस्ते {name}, बस पूछ रहे हैं — *{doctor}* के साथ *{date}* की मुलाकात के बाद आप कैसे हैं? कृपया *1-5* रिप्लाई करें। 🙏",
        "thank_you_negative": "आपका फीडबैक देने के लिए धन्यवाद, {name}।\n\nमैंने आपकी {score}/5 रेटिंग नोट कर ली है और हमारी टीम आपसे व्यक्तिगत रूप से संपर्क करेगी।\n\nअगर अभी किसी से बात करना चाहते हैं, तो *'Speak to staff'* रिप्लाई करें।",
        "thank_you_positive_with_review": "आपके {score}-स्टार रेटिंग के लिए धन्यवाद, {name}! 😊\n\nहम चाहते हैं कि आप अपना अनुभव सार्वजनिक रूप से साझा करें। इससे दूसरे मरीजों को अच्छी देखभाल ढूंढने में मदद मिलती है।\n\n👉 Google Review दें: {review_url}\n\n(कोई दबाव नहीं — सिर्फ अगर आप चाहें!)",
        "thank_you_positive_no_review": "आपके फीडबैक के लिए धन्यवाद, {name}।\n\nअगर फॉलो-अप अपॉइंटमेंट चाहिए या कोई सवाल हो, तो कभी भी *'Speak to staff'* रिप्लाई करें।",
        "thank_you_after_review": "रिव्यू छोड़ने के लिए धन्यवाद, {name}! 🌟 आपका फीडबैक दूसरे मरीजों को अच्छी देखभाल ढूंढने में मदद करता है। दिल से धन्यवाद! 🙏",
        "reminder_subject": "क्विक चेक-इन: आप कैसे हैं?"
    },
    "ta": {
        "greeting": "👋 வணக்கம் {name},\n\n*{clinic}* இன் பக்கம் *{doctor}* உடன் *{date}* சந்திப்புக்கு பின் உங்கள் ஆரோக்கியம் விசேஷிப்பதற்காக இந்த செய்தி.\n\nஇன்று நீங்கள் எப்படி உணர்கிறீர்கள்? *1 முதல் 5* வரை மதிப்பெண்ணை தெரிவியுங்கள்:\n• *5* - மிக நன்றாக / முழுமையாக விறotti விட்டு\n• *4* - மிகவும் நல்லது\n• *3* - அதேபோல்\n• *1-2* - இன்னும் நல் அல்ல / பின்தொடர்வு தேவை\n\nஉங்கள் கருத்து எங்களுக்கு மேம்பாட்டுக்குத் துணை! 🙏",
        "reminder": "👋 வணக்கம் {name}, *{doctor}* உடன் *{date}* சந்திப்புக்குப் பின் நீங்கள் எப்படி இருக்கிறீர்கள்? *1-5* Zwischen reply செய்யுங்கள். 🙏",
        "thank_you_negative": "உங்கள் கருத்து பகிர்ந்ததற்கு நன்றி, {name}.\n\nஉங்கள் {score}/5 மதிப்பெண்ணை நாங்கள் குறிப்பிட்டுள்ளோம், எங்கள் தBarcelona_india_திரும்ப மீண்டும் தொடர்பு கொள்வோம்.\n\nஇப்போது வேறு யாரோடு பேச விரும்பினால், *'Speak to staff'* என்று பதிலளிக்கவும்.",
        "thank_you_positive_with_review": "உங்கள் {score}-நட்சத்திர மதிப்பெண்ணுக்கு நன்றி, {name}! 😊\n\nஉங்கள் அனுபவத்தை பொதுவாக பகிர்ந்து கொள்ள வேண்டுகிறோம். இது மற்ற நோயாளிகளுக்கு தரமான பராமரிப்பைக் கண்டுபிடிப்பதில் உதவும்.\n\n👉 Google Review கொடுக்க: {review_url}\n\n(ஏதே அனjenja இல்லை — நீங்கள் விரும்பினால் மட்டும்!)",
        "thank_you_positive_no_review": "உங்கள் கருத்துக்கு நன்றி, {name}.\n\nதொடர்தொடர் நியமனம் அல்லது கேள்விகள் இருப்பின், எப்போதும் *'Speak to staff'* என்று பதிலளிக்கவும்.",
        "thank_you_after_review": "ரিভ್ಯೂ விட்டதற்கு நன்றி, {name}! 🌟 உங்கள் கருத்து பிற நோயாளிகளுக்கு நல்ல பராமரிப்பைக் கண்டுபிடிப்பதில் உதவுகிறது. மனதில் இருந்து நன்றி! 🙏",
        "reminder_subject": "விரைவு چেক-ਇன்: நீங்கள் எப்படி இருக்கிறீர்கள்?"
    }
}

DEFAULT_TEMPLATE = FOLLOWUP_TEMPLATES["en"]

@dataclass
class FollowupMessage:
    greeting: str
    reminder: str
    thank_you_negative: str
    thank_you_positive_with_review: str
    thank_you_positive_no_review: str
    thank_you_after_review: str

def get_template(lang: str) -> FollowupMessage:
    """Get follow-up template for a language."""
    t = FOLLOWUP_TEMPLATES.get(lang, DEFAULT_TEMPLATE)
    return FollowupMessage(**t)

def build_followup_message(appt: Dict, config, lang: str = "en") -> str:
    """Build post-consultation follow-up message in specified language."""
    template = get_template(lang)
    date_str = appt['starts_at'].strftime('%A, %B %d') if lang == 'en' else appt['starts_at'].strftime('%d %B %Y')
    return template.greeting.format(
        name=appt['patient_name'],
        clinic=config.name,
        doctor=appt['doctor_name'],
        date=date_str
    )

def build_reminder_message(appt: Dict, config, lang: str = "en") -> str:
    """Build follow-up reminder message."""
    template = get_template(lang)
    date_str = appt['starts_at'].strftime('%A, %B %d') if lang == 'en' else appt['starts_at'].strftime('%d %B %Y')
    return template.reminder.format(
        name=appt['patient_name'],
        doctor=appt['doctor_name'],
        date=date_str
    )

def build_thank_you_message(
    pc_row: Dict, 
    score: int, 
    config, 
    lang: str = "en",
    review_url: str = None
) -> str:
    """Build thank you message based on score."""
    template = get_template(lang)
    
    if score <= 3:
        return template.thank_you_negative.format(
            name=pc_row['patient_name'],
            score=score
        )
    
    # Positive feedback (4-5)
    if config.google_review_url and review_url is None:
        review_url = config.google_review_url
    
    if review_url:
        return template.thank_you_positive_with_review.format(
            name=pc_row['patient_name'],
            score=score,
            review_url=review_url
        )
    else:
        return template.thank_you_positive_no_review.format(
            name=pc_row['patient_name']
        )

def build_thank_you_after_review(pc_row: Dict, lang: str = "en") -> str:
    """Build thank you message after patient leaves a review."""
    template = get_template(lang)
    return template.thank_you_after_review.format(name=pc_row['patient_name'])

def build_reminder_message(appt: Dict, config, lang: str = "en") -> str:
    """Build reminder message for follow-up."""
    template = get_template(lang)
    date_str = appt['starts_at'].strftime('%A, %B %d') if lang == 'en' else appt['starts_at'].strftime('%d %B %Y')
    return template.reminder.format(
        name=appt['patient_name'],
        doctor=appt['doctor_name'],
        date=date_str
    )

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
        # Get patient's preferred language
        patient = await get_patient_by_phone(appt["patient_phone"], clinic_id)
        lang = patient.get("language", "en") if patient else "en"
        
        # Create post-consultation record
        pc = await create_post_consultation(
            appointment_id=appt["id"],
            patient_phone=appt["patient_phone"],
            patient_name=appt["patient_name"],
            consultation_date=appt["starts_at"].date(),
            clinic_id=clinic_id
        )
        
        # Send follow-up message in patient's language
        message = build_followup_message(appt, config, lang)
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

async def send_followup_reminders(clinic_id: str = None) -> Dict[str, int]:
    """Send reminders to patients who haven't responded to follow-up within 24h."""
    from app.repo.base import fetch_all
    from app.repo.reviews import get_post_consultation_by_appointment
    from app.repo.appointments import list_awaiting_followup
    
    # Find post-consultations sent 24h ago that haven't received feedback
    yesterday = (datetime.now() - timedelta(days=1)).date()
    
    rows = await fetch_all(
        """
        SELECT pc.*, a.starts_at, a.doctor_name, p.language
        FROM post_consultations pc
        JOIN appointments a ON pc.appointment_id = a.id
        JOIN patients p ON a.patient_id = p.id
        WHERE pc.status = 'sent'
        AND pc.followup_sent_at::date = :yesterday
        AND pc.feedback_score IS NULL
        """,
        {"yesterday": yesterday},
        clinic_id
    )
    
    sent = 0
    errors = 0
    
    for row in rows:
        appt = {
            "patient_name": row["patient_name"],
            "doctor_name": row["doctor_name"],
            "starts_at": row["starts_at"],
            "patient_phone": row["patient_phone"]
        }
        lang = row.get("language", "en")
        
        # Send reminder
        message = build_reminder_message(appt, get_current_clinic(), lang)
        success = await send_whatsapp_message(
            row["patient_phone"],
            message,
            clinic_id=clinic_id
        )
        
        if success:
            sent += 1
        else:
            errors += 1
    
    return {"targeted": len(rows), "sent": sent, "errors": errors}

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
        AND pc.feedback_score IS NULL
        ORDER BY pc.id DESC LIMIT 1
        """,
        {"phone": f"%{phone[-10:]}%"},
        clinic_id
    )
    
    if not pc_row:
        return None
    
    # Get patient's language
    patient = await get_patient_by_phone(phone, clinic_id)
    lang = patient.get("language", "en") if patient else "en"
    
    # Record feedback
    await record_feedback(pc_row["id"], score, clinic_id)
    
    # Handle based on score
    config = get_current_clinic()
    
    if score <= 3:
        # Negative feedback - escalate to staff
        from app.repo.escalations import log_feedback_escalation
        await log_feedback_escalation(
            phone=phone,
            patient_name=pc_row["patient_name"],
            rating=score,
            appointment_id=pc_row["appointment_id"],
            clinic_id=clinic_id
        )
        
        template = get_template(lang)
        return template.thank_you_negative.format(
            name=pc_row['patient_name'],
            score=score
        )
    
    # Positive feedback (4-5) - offer Google review
    review_url = config.google_review_url if score >= 4 else None
    return build_thank_you_message(pc_row, score, config, lang, review_url)

async def handle_review_click(phone: str, clinic_id: str = None) -> Optional[str]:
    """Handle when patient clicks Google Review link."""
    from app.repo.base import fetch_one
    
    # Find recent post-consultation for this patient
    pc_row = await fetch_one(
        """
        SELECT pc.* FROM post_consultations pc
        JOIN appointments a ON pc.appointment_id = a.id
        JOIN patients p ON a.patient_id = p.id
        WHERE p.phone LIKE :phone
        AND pc.feedback_score >= 4
        AND pc.review_clicked = false
        ORDER BY pc.id DESC LIMIT 1
        """,
        {"phone": f"%{phone[-10:]}%"},
        clinic_id
    )
    
    if not pc_row:
        return None
    
    # Mark review as clicked
    from app.repo.reviews import execute
    await execute(
        "UPDATE post_consultations SET review_clicked = true, review_clicked_at = NOW() WHERE id = :id",
        {"id": pc_row["id"]},
        clinic_id
    )
    
    # Get patient language
    patient = await get_patient_by_phone(phone, clinic_id)
    lang = patient.get("language", "en") if patient else "en"
    
    return build_thank_you_after_review(pc_row, lang)

async def get_followup_stats(clinic_id: str = None) -> Dict[str, Any]:
    """Get follow-up statistics."""
    from app.repo.reviews import get_review_stats
    from app.repo.base import fetch_one
    
    stats = await get_review_stats(clinic_id)
    
    # Add follow-up specific stats
    pending = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'pending'",
        {}, clinic_id
    )
    sent = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'sent'",
        {}, clinic_id
    )
    completed = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'completed'",
        {}, clinic_id
    )
    review_clicked = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE review_clicked = true",
        {}, clinic_id
    )
    
    stats.update({
        "pending_followups": pending["count"] if pending else 0,
        "sent_followups": sent["count"] if sent else 0,
        "completed_followups": completed["count"] if completed else 0,
        "review_clicks": review_clicked["count"] if review_clicked else 0,
        "review_conversion_rate": round(
            (review_clicked["count"] / completed["count"] * 100) if completed and completed["count"] > 0 else 0, 1
        )
    })
    
    return stats