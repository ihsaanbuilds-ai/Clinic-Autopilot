"""Emergency detection and triage for patient messages.

Detects red-flag symptoms that require immediate medical attention
and should never be handled by the AI.
"""
from dataclasses import dataclass
from typing import Optional, List
import re

@dataclass
class RedFlag:
    category: str
    matched_text: str
    severity: str = "high"  # high, medium

# Emergency keywords organized by category
EMERGENCY_KEYWORDS = {
    "chest_pain": [
        r"\bchest\s+pain\b", r"\bchest\s+tightness\b", r"\bchest\s+pressure\b",
        r"\bheart\s+attack\b", r"\bangina\b", r"\bcardiac\b",
    ],
    "breathing_difficulty": [
        r"\bcan'?t\s+breathe\b", r"\bcannot\s+breathe\b", r"\bshortness\s+of\s+breath\b",
        r"\bdifficulty\s+breathing\b", r"\bgasping\b", r"\bchoking\b",
        r"\basthma\s+attack\b", r"\bwheezing\b",
    ],
    "severe_bleeding": [
        r"\buncontrolled\s+bleeding\b", r"\bheavy\s+bleeding\b", r"\bwon'?t\s+stop\s+bleeding\b",
        r"\bprofuse\s+bleeding\b", r"\bhemorrhage\b",
    ],
    "stroke_signs": [
        r"\bfacial\s+drooping\b", r"\bface\s+droop\b", r"\barm\s+weakness\b",
        r"\bspeech\s+difficulty\b", r"\bslurred\s+speech\b", r"\bstroke\b",
        r"\btia\b", r"\btransient\s+ischemic\b",
    ],
    "severe_pain": [
        r"\bworst\s+pain\b", r"\bexcruciating\s+pain\b", r"\bunbearable\s+pain\b",
        r"\b10/10\s+pain\b", r"\bten\s+out\s+of\s+ten\b",
    ],
    "allergy_anaphylaxis": [
        r"\banaphyla\b", r"\ballergic\s+reaction\b", r"\bthroat\s+swelling\b",
        r"\btongue\s+swelling\b", r"\blip\s+swelling\b", r"\bhives\b",
        r"\bdifficulty\s+swallowing\b",
    ],
    "trauma": [
        r"\bhead\s+injury\b", r"\bhead\s+trauma\b", r"\bunconscious\b",
        r"\bpassed\s+out\b", r"\bfainted\b", r"\bseizure\b",
        r"\bbroken\s+bone\b", r"\bfracture\b",
    ],
    "pregnancy_emergency": [
        r"\bpregnant\s+and\s+bleeding\b", r"\bmiscarriage\b", r"\bectopic\b",
        r"\bwater\s+broke\b", r"\bcontractions\b.*\bpregnant\b",
    ],
    "infection_sepsis": [
        r"\bhigh\s+fever\b.*\bconfus\b", r"\bsepsis\b", r"\bseptic\b",
        r"\bfever\s+and\s+chills\b.*\bconfus\b",
    ],
    "dental_emergency": [
        r"\bknocked\s+out\s+tooth\b", r"\btooth\s+knocked\s+out\b",
        r"\bsevere\s+toothache\b.*\bswelling\b", r"\bdental\s+abscess\b",
        r"\buncontrolled\s+dental\s+bleeding\b",
    ],
}

# Compile regex patterns
COMPILED_PATTERNS = {}
for category, patterns in EMERGENCY_KEYWORDS.items():
    COMPILED_PATTERNS[category] = [re.compile(p, re.IGNORECASE) for p in patterns]

# Emergency contact numbers (India)
EMERGENCY_NUMBERS = "108 (Ambulance), 102 (Health Helpline), 112 (Emergency)"

def detect_red_flag(text: str) -> Optional[RedFlag]:
    """
    Detect emergency keywords in patient message.
    Returns RedFlag if found, None otherwise.
    """
    text_lower = text.lower()
    
    for category, patterns in COMPILED_PATTERNS.items():
        for pattern in patterns:
            match = pattern.search(text_lower)
            if match:
                return RedFlag(
                    category=category,
                    matched_text=match.group(),
                    severity="high"
                )
    return None

def emergency_reply(clinic_name: str) -> str:
    """Generate emergency response message."""
    return (
        f"🚨 *URGENT MEDICAL NOTICE*:\n\n"
        f"This automated scheduling line cannot evaluate or manage medical emergencies.\n\n"
        f"If you are experiencing a medical emergency, please call:\n"
        f"📞 *{EMERGENCY_NUMBERS}*\n\n"
        f"Or proceed immediately to the nearest Hospital Emergency Room.\n\n"
        f"Your message has been flagged for immediate clinic team review."
    )

def get_emergency_numbers() -> str:
    """Get emergency contact numbers."""
    return EMERGENCY_NUMBERS

# Non-emergency but urgent keywords (for escalation)
URGENT_KEYWORDS = [
    r"\bspeak\s+to\s+(?:staff|doctor|human|person)\b",
    r"\btalk\s+to\s+(?:staff|doctor|human|person)\b",
    r"\bhuman\b", r"\boperator\b", r"\breceptionist\b",
    r"\burgent\b", r"\bemergency\b", r"\basap\b",
    r"\bcomplaint\b", r"\bcomplain\b", r"\bissue\b",
    r"\bbilling\s+question\b", r"\bbill\s+question\b",
    r"\binsurance\b", r"\bclaim\b",
]

URGENT_COMPILED = [re.compile(p, re.IGNORECASE) for p in URGENT_KEYWORDS]

def detect_urgent_request(text: str) -> bool:
    """Detect if patient wants to speak to human staff."""
    text_lower = text.lower()
    for pattern in URGENT_COMPILED:
        if pattern.search(text_lower):
            return True
    return False