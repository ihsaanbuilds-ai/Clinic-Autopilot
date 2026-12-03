"""Intent classification for patient messages.

Uses rule-based matching with optional LLM enhancement for accurate intent detection.
"""
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from enum import Enum
import re
import json

class Intent(str, Enum):
    GREET = "greet"
    THANKS = "thanks"
    BOOK = "book"
    AVAILABILITY = "availability"
    CANCEL = "cancel"
    RESCHEDULE = "reschedule"
    WAITLIST = "waitlist"
    WAITLIST_STATUS = "waitlist_status"
    CONFIRM = "affirm"
    DENY = "deny"
    FAQ_HOURS = "faq_hours"
    FAQ_FEES = "faq_fees"
    FAQ_LOCATION = "faq_location"
    FAQ_DOCTORS = "faq_doctors"
    FAQ_INSURANCE = "faq_insurance"
    FAQ_PARKING = "faq_parking"
    STATUS = "status"
    ESCALATE = "escalate"
    FEEDBACK = "feedback"
    OTHER = "other"

@dataclass
class Entities:
    """Extracted entities from message."""
    date: Optional[str] = None  # YYYY-MM-DD
    time_minutes: Optional[int] = None  # Minutes from midnight
    from_min: Optional[int] = None
    to_min: Optional[int] = None
    doctor_hint: Optional[str] = None
    name: Optional[str] = None
    option_index: Optional[int] = None
    rating: Optional[int] = None
    appointment_id: Optional[int] = None
    waitlist_id: Optional[int] = None

@dataclass
class IntentResult:
    intent: Intent
    confidence: float
    entities: Entities
    raw_text: str

# Rule-based patterns for each intent
INTENT_PATTERNS = {
    Intent.GREET: [
        r"^\s*(hi|hello|hey|namaste|namaskar|vanakkam|suprabhat|good\s+(morning|afternoon|evening))\b",
        r"^\s*(hii|hiii|helloo)\b",
    ],
    Intent.THANKS: [
        r"\b(thank\s+you|thanks|thx|ty|dhanyavaad|shukriya|nandri)\b",
    ],
    Intent.BOOK: [
        r"\b(book|schedule|appointment|slot)\b",
        r"\bi\s+(want|need|would\s+like)\s+to\s+(book|schedule)\b",
        r"\bmake\s+an?\s+appointment\b",
    ],
    Intent.AVAILABILITY: [
        r"\b(availab|open\s+slot|free\s+slot|when\s+(is|are)\s+(?:the\s+)?(?:doctor|slots?))\b",
        r"\bwhat\s+(times?|slots?)\s+(?:are\s+)?(?:available|open|free)\b",
        r"\bwhen\s+can\s+i\s+(?:see|book)\b",
    ],
    Intent.CANCEL: [
        r"\b(cancel|cancell)\b",
        r"\bcall\s+off\b",
    ],
    Intent.RESCHEDULE: [
        r"\b(reschedul|change\s+(?:time|appointment|slot)|move\s+(?:my\s+)?(?:appointment|slot))\b",
    ],
    Intent.WAITLIST: [
        r"\b(waitlist|wait\s+list|waiting\s+list|put\s+me\s+on\s+(?:the\s+)?(?:waitlist|list))\b",
        r"\bnotify\s+me\b",
    ],
    Intent.WAITLIST_STATUS: [
        r"\b(waitlist\s+status|my\s+position|queue\s+position)\b",
    ],
    Intent.CONFIRM: [
        r"^\s*(yes|yeah|yep|yup|ok|okay|sure|confirm|haan|theek|haanji|ha)\s*$",
        r"^\s*(1|one)\s*$",
    ],
    Intent.DENY: [
        r"^\s*(no|nope|nah|cancel|deny|nahi|mat|nahin)\s*$",
        r"^\s*(2|two)\s*$",
    ],
    Intent.FAQ_HOURS: [
        r"\b(hours|timing|when\s+(?:open|close|opens|closes)|clinic\s+(?:hours|time))\b",
    ],
    Intent.FAQ_FEES: [
        r"\b(fee|cost|price|charge|how\s+much|rate)\b",
    ],
    Intent.FAQ_LOCATION: [
        r"\b(location|address|where\s+(?:are|is)\s+(?:you|clinic)|directions|map)\b",
    ],
    Intent.FAQ_DOCTORS: [
        r"\b(which\s+doctor|doctors|specialist|specialty)\b",
    ],
    Intent.FAQ_INSURANCE: [
        r"\b(insurance|cashless|mediclaim|tp)\b",
    ],
    Intent.FAQ_PARKING: [
        r"\b(parking|park)\b",
    ],
    Intent.STATUS: [
        r"\b(status|my\s+appointment|upcoming|booked)\b",
    ],
    Intent.ESCALATE: [
        r"\b(speak\s+to|talk\s+to)\s+(?:staff|doctor|human|person)\b",
        r"\b(human|operator|receptionist)\b",
        r"\btransfer\s+me\b",
    ],
}

# Compile patterns
COMPILED_INTENT_PATTERNS = {
    intent: [re.compile(p, re.IGNORECASE) for p in patterns]
    for intent, patterns in INTENT_PATTERNS.items()
}

# Entity extraction patterns
DATE_PATTERNS = [
    (re.compile(r"\b(today)\b", re.IGNORECASE), "today"),
    (re.compile(r"\b(tomorrow)\b", re.IGNORECASE), "tomorrow"),
    (re.compile(r"\b(day\s+after\s+tomorrow)\b", re.IGNORECASE), "day_after_tomorrow"),
    (re.compile(r"\b(this\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.IGNORECASE), "this_weekday"),
    (re.compile(r"\b(next\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.IGNORECASE), "next_weekday"),
    (re.compile(r"\b(\d{1,2})[\/\-](\d{1,2})[\/\-](\d{4})\b"), "dd_mm_yyyy"),
    (re.compile(r"\b(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})\b"), "yyyy_mm_dd"),
    (re.compile(r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{4})?\b", re.IGNORECASE), "dd_mmm_yyyy"),
]

TIME_PATTERNS = [
    (re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", re.IGNORECASE), "hh_mm"),
    (re.compile(r"\b(\d{1,2})\s*(am|pm)\b", re.IGNORECASE), "h_ampm"),
    (re.compile(r"\b(morning|afternoon|evening)\b", re.IGNORECASE), "period"),
]

DOCTOR_PATTERNS = [
    (re.compile(r"\b(dr\.?\s+\w+)\b", re.IGNORECASE), "dr_name"),
    (re.compile(r"\b(with|see)\s+(dr\.?\s+\w+)\b", re.IGNORECASE), "with_dr"),
]

OPTION_INDEX_PATTERN = re.compile(r"^\s*(\d+)\s*$")

RATING_PATTERN = re.compile(r"^\s*([1-5])\s*$")

APPOINTMENT_ID_PATTERN = re.compile(r"\b(?:appointment|appt|booking)\s*#?\s*(\d+)\b", re.IGNORECASE)

WAITLIST_ID_PATTERN = re.compile(r"\b(?:waitlist|wl)\s*#?\s*(\d+)\b", re.IGNORECASE)

NAME_PATTERNS = [
    re.compile(r"\b(my\s+name\s+is\s+|i'?m\s+|this\s+is\s+)([A-Za-z][A-Za-z\s.'-]{1,40})", re.IGNORECASE),
    re.compile(r"^([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\s*$"),  # Just a name
]

def parse_date(text: str, reference_date: datetime = None) -> Optional[str]:
    """Parse date from text, return YYYY-MM-DD."""
    from datetime import datetime, timedelta
    
    if reference_date is None:
        reference_date = datetime.now()
    
    text_lower = text.lower()
    
    # Direct matches
    if "today" in text_lower:
        return reference_date.date().isoformat()
    if "tomorrow" in text_lower:
        return (reference_date + timedelta(days=1)).date().isoformat()
    if "day after tomorrow" in text_lower:
        return (reference_date + timedelta(days=2)).date().isoformat()
    
    # This/next weekday
    weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for i, day in enumerate(weekdays):
        if f"this {day}" in text_lower:
            days_ahead = (i - reference_date.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return (reference_date + timedelta(days=days_ahead)).date().isoformat()
        if f"next {day}" in text_lower:
            days_ahead = (i - reference_date.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            days_ahead += 7
            return (reference_date + timedelta(days=days_ahead)).date().isoformat()
    
    # DD/MM/YYYY or DD-MM-YYYY
    match = re.search(r"\b(\d{1,2})[\/\-](\d{1,2})[\/\-](\d{4})\b", text)
    if match:
        d, m, y = match.groups()
        return f"{y}-{int(m):02d}-{int(d):02d}"
    
    # YYYY-MM-DD
    match = re.search(r"\b(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})\b", text)
    if match:
        y, m, d = match.groups()
        return f"{y}-{int(m):02d}-{int(d):02d}"
    
    # DD MMM YYYY
    match = re.search(r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{4})?\b", text, re.IGNORECASE)
    if match:
        d, mon, y = match.groups()
        months = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}
        year = int(y) if y else reference_date.year
        return f"{year}-{months[mon.lower()]:02d}-{int(d):02d}"
    
    return None

def parse_time(text: str) -> Optional[int]:
    """Parse time from text, return minutes from midnight."""
    # HH:MM AM/PM
    match = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text, re.IGNORECASE)
    if match:
        h, m, ampm = match.groups()
        h, m = int(h), int(m)
        if ampm:
            ampm = ampm.lower()
            if ampm == "pm" and h < 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
        return h * 60 + m
    
    # H AM/PM
    match = re.search(r"\b(\d{1,2})\s*(am|pm)\b", text, re.IGNORECASE)
    if match:
        h, ampm = match.groups()
        h = int(h)
        if ampm.lower() == "pm" and h < 12:
            h += 12
        elif ampm.lower() == "am" and h == 12:
            h = 0
        return h * 60
    
    # Morning/afternoon/evening
    text_lower = text.lower()
    if "morning" in text_lower:
        return 10 * 60  # 10:00
    if "afternoon" in text_lower:
        return 14 * 60  # 14:00
    if "evening" in text_lower:
        return 16 * 60  # 16:00
    
    return None

def extract_entities(text: str, doctors: List = None) -> Entities:
    """Extract all entities from text."""
    entities = Entities()
    
    # Date
    entities.date = parse_date(text)
    
    # Time
    entities.time_minutes = parse_time(text)
    
    # Time range (from-to)
    time_range_match = re.search(r"\b(\d{1,2}):?(\d{2})?\s*[-–]\s*(\d{1,2}):?(\d{2})?\s*(am|pm)?\b", text, re.IGNORECASE)
    if time_range_match:
        h1, m1, h2, m2, ampm = time_range_match.groups()
        h1, m1 = int(h1), int(m1 or 0)
        h2, m2 = int(h2), int(m2 or 0)
        if ampm and ampm.lower() == "pm":
            if h1 < 12: h1 += 12
            if h2 < 12: h2 += 12
        entities.from_min = h1 * 60 + m1
        entities.to_min = h2 * 60 + m2
    elif entities.time_minutes is not None:
        entities.from_min = entities.time_minutes
        entities.to_min = entities.time_minutes + 30  # Default 30 min window
    
    # Doctor hint
    for pattern, _ in DOCTOR_PATTERNS:
        match = pattern.search(text)
        if match:
            entities.doctor_hint = match.group(1)
            break
    
    # Name
    for pattern in NAME_PATTERNS:
        match = pattern.search(text)
        if match:
            entities.name = match.group(2) if match.lastindex >= 2 else match.group(1)
            entities.name = entities.name.strip()
            break
    
    # Option index (1, 2, 3...)
    match = OPTION_INDEX_PATTERN.match(text.strip())
    if match:
        entities.option_index = int(match.group(1))
    
    # Rating (1-5)
    match = RATING_PATTERN.match(text.strip())
    if match:
        entities.rating = int(match.group(1))
    
    # Appointment ID
    match = APPOINTMENT_ID_PATTERN.search(text)
    if match:
        entities.appointment_id = int(match.group(1))
    
    # Waitlist ID
    match = WAITLIST_ID_PATTERN.search(text)
    if match:
        entities.waitlist_id = int(match.group(1))
    
    return entities

def classify(text: str, doctors: List = None) -> IntentResult:
    """
    Classify intent of a message using rule-based patterns.
    Returns IntentResult with intent, confidence, and entities.
    """
    entities = extract_entities(text, doctors)
    
    # Check patterns in priority order
    intent_priority = [
        Intent.CANCEL,
        Intent.RESCHEDULE,
        Intent.BOOK,
        Intent.AVAILABILITY,
        Intent.WAITLIST,
        Intent.WAITLIST_STATUS,
        Intent.ESCALATE,
        Intent.STATUS,
        Intent.FAQ_HOURS,
        Intent.FAQ_FEES,
        Intent.FAQ_LOCATION,
        Intent.FAQ_DOCTORS,
        Intent.FAQ_INSURANCE,
        Intent.FAQ_PARKING,
        Intent.CONFIRM,
        Intent.DENY,
        Intent.GREET,
        Intent.THANKS,
    ]
    
    for intent in intent_priority:
        for pattern in COMPILED_INTENT_PATTERNS[intent]:
            if pattern.search(text):
                confidence = 0.9 if intent in (Intent.CANCEL, Intent.RESCHEDULE, Intent.BOOK) else 0.8
                return IntentResult(
                    intent=intent,
                    confidence=confidence,
                    entities=entities,
                    raw_text=text
                )
    
    # Default to OTHER
    return IntentResult(
        intent=Intent.OTHER,
        confidence=0.1,
        entities=entities,
        raw_text=text
    )

# Optional LLM enhancement (if OpenAI API key available)
async def classify_with_llm(text: str, doctors: List = None) -> IntentResult:
    """Enhance classification with LLM if available."""
    # First do rule-based
    result = classify(text, doctors)
    
    # If high confidence or no LLM, return rule-based
    if result.confidence >= 0.85:
        return result
    
    # TODO: Add LLM classification here if OPENAI_API_KEY is set
    # This would use a structured prompt to classify intent and extract entities
    
    return result