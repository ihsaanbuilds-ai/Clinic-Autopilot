"""Domain models for clinic operations.

These are pure Python dataclasses representing the core entities.
Database access is handled by the repository layer.
"""
from dataclasses import dataclass, field
from datetime import datetime, date, time
from typing import Optional, List, Dict, Any
from enum import Enum
import json

class AppointmentStatus(str, Enum):
    BOOKED = "booked"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
    COMPLETED = "completed"
    ARRIVED = "arrived"
    RESCHEDULE_REQUESTED = "reschedule_requested"

class AppointmentSource(str, Enum):
    WHATSAPP = "whatsapp"
    VOICE = "voice"
    ADMIN = "admin"

class WaitlistStatus(str, Enum):
    WAITING = "waiting"
    OFFERED = "offered"
    BOOKED = "booked"
    EXPIRED = "expired"
    CANCELLED = "cancelled"

class EscalationKind(str, Enum):
    EMERGENCY = "emergency"
    FEEDBACK = "feedback"
    OPS = "ops"

class EscalationPriority(str, Enum):
    HIGH = "high"
    NORMAL = "normal"

class EscalationStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    CLOSED = "closed"

@dataclass
class Doctor:
    id: int
    name: str
    specialty: str
    fee_paise: int
    consult_minutes: int = 15
    phone: Optional[str] = None
    active: bool = True
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class DoctorHours:
    id: int
    doctor_id: int
    weekday: int  # 0=Sunday
    start_min: int  # Minutes from midnight
    end_min: int

@dataclass
class DoctorLeave:
    id: int
    doctor_id: int
    start_date: date
    end_date: date
    reason: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class WorkingHours:
    """Clinic working hours for a day."""
    open: time
    close: time
    closed: bool = False

@dataclass
class Patient:
    id: int
    phone: str
    name: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class Appointment:
    id: int
    doctor_id: int
    patient_id: int
    starts_at: datetime
    ends_at: datetime
    status: AppointmentStatus = AppointmentStatus.BOOKED
    source: AppointmentSource = AppointmentSource.WHATSAPP
    cancel_reason: Optional[str] = None
    followed_up_at: Optional[datetime] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    
    # Denormalized for convenience
    doctor_name: Optional[str] = None
    patient_name: Optional[str] = None
    patient_phone: Optional[str] = None

@dataclass
class WaitlistEntry:
    id: int
    patient_id: int
    doctor_id: int
    preferred_date: date
    preferred_start_min: Optional[int] = None
    preferred_end_min: Optional[int] = None
    status: WaitlistStatus = WaitlistStatus.WAITING
    offered_for: Optional[datetime] = None
    offered_until: Optional[datetime] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    
    # Denormalized
    patient_name: Optional[str] = None
    patient_phone: Optional[str] = None
    doctor_name: Optional[str] = None

@dataclass
class ConversationState:
    phone: str
    state: Dict[str, Any] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class Escalation:
    id: int
    phone: str
    patient_id: Optional[int] = None
    kind: EscalationKind = EscalationKind.EMERGENCY
    priority: EscalationPriority = EscalationPriority.HIGH
    message: str = ""
    status: EscalationStatus = EscalationStatus.OPEN
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class Review:
    id: int
    patient_id: int
    appointment_id: Optional[int] = None
    rating: int = 0  # 1-5
    comment: Optional[str] = None
    routed_public: bool = False
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class PostConsultation:
    id: int
    appointment_id: int
    patient_phone: str
    patient_name: str
    consultation_date: date
    followup_sent_at: Optional[datetime] = None
    feedback_score: Optional[int] = None  # 1-5
    status: str = "pending"  # pending, sent, completed
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class SlotOption:
    """Available appointment slot with full details."""
    doctor_id: int
    doctor_name: str
    specialty: str
    fee_paise: int
    date: str  # YYYY-MM-DD
    minutes: int  # Minutes from midnight
    starts_at: datetime
    ends_at: datetime

@dataclass
class BlockedDate:
    id: int
    doctor_id: int
    blocked_date: date
    reason: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)

@dataclass
class SlotHold:
    id: int
    doctor_id: int
    slot_datetime: datetime
    holder_phone: str
    expires_at: datetime

# Type aliases for common queries
AppointmentWithDetails = Appointment
WaitlistWithDetails = WaitlistEntry