"""Multi-tenant clinic configuration.

Loads configuration per clinic from the clinic's database settings table,
with fallback to environment variables for global defaults.
"""
import os
from dataclasses import dataclass, field
from typing import Optional, Dict, Any
from datetime import time
import json
import logging

from app.core.database import get_db_manager

logger = logging.getLogger(__name__)

@dataclass
class WorkingHours:
    """Clinic working hours for a day."""
    open: time
    close: time
    closed: bool = False

@dataclass
class ClinicConfig:
    """Complete clinic configuration."""
    clinic_id: str
    clinic_slug: str
    name: str
    timezone: str = "Asia/Kolkata"
    
    # Contact info
    whatsapp_number: Optional[str] = None
    voice_number: Optional[str] = None
    clinic_address: Optional[str] = None
    clinic_phone: Optional[str] = None
    clinic_email: Optional[str] = None
    
    # Business settings
    default_fee_paise: int = 50000  # ₹500
    currency: str = "INR"
    language: str = "en"
    google_review_url: Optional[str] = None
    
    # Working hours (0=Sunday, 6=Saturday)
    working_hours: Dict[int, WorkingHours] = field(default_factory=dict)
    
    # Feature flags
    reminder_24h_enabled: bool = True
    reminder_2h_enabled: bool = True
    followup_enabled: bool = True
    followup_days_after: int = 2
    waitlist_offer_ttl_minutes: int = 30
    slot_hold_minutes: int = 10
    
    # Emergency
    emergency_numbers: list = field(default_factory=lambda: ["108", "102", "112"])
    
    # License
    license_plan: str = "TRIAL"
    license_status: str = "active"
    license_expires_at: Optional[str] = None
    
    # Voice/TTS
    sarvam_api_key: Optional[str] = None
    sarvam_speaker: str = "kavya"
    
    # LLM
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"

    @property
    def working_slots(self) -> list[str]:
        """Generate list of working time slots from hours config."""
        # Default slots if not configured
        if not self.working_hours:
            return [
                "09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
                "12:00", "12:30", "14:00", "14:30", "15:00", "15:30",
                "16:00", "16:30", "17:00",
            ]
        
        # Find the earliest open and latest close across all days
        all_opens = [h.open for h in self.working_hours.values() if not h.closed]
        all_closes = [h.close for h in self.working_hours.values() if not h.closed]
        
        if not all_opens:
            return []
        
        earliest_open = min(all_opens)
        latest_close = max(all_closes)
        
        # Generate 30-minute slots
        slots = []
        current_minutes = earliest_open.hour * 60 + earliest_open.minute
        end_minutes = latest_close.hour * 60 + latest_close.minute
        
        while current_minutes <= end_minutes - 30:
            hours = current_minutes // 60
            mins = current_minutes % 60
            slots.append(f"{hours:02d}:{mins:02d}")
            current_minutes += 30
        
        return slots

    def is_time_slot_valid(self, slot: str) -> bool:
        """Check if a time slot is within working hours."""
        return slot in self.working_slots

    def is_day_open(self, weekday: int) -> bool:
        """Check if clinic is open on a given weekday (0=Sunday)."""
        hours = self.working_hours.get(weekday)
        return hours is not None and not hours.closed

# In-memory cache for clinic configs
_config_cache: Dict[str, ClinicConfig] = {}
_cache_timestamps: Dict[str, float] = {}
CACHE_TTL = 300  # 5 minutes

async def load_clinic_config(clinic_id: str, force_reload: bool = False) -> ClinicConfig:
    """Load clinic configuration from database with caching."""
    import time
    
    now = time.time()
    if not force_reload and clinic_id in _config_cache:
        if now - _cache_timestamps.get(clinic_id, 0) < CACHE_TTL:
            return _config_cache[clinic_id]
    
    db_manager = get_db_manager()
    
    try:
        async with db_manager.session(clinic_id) as session:
            # Load settings from clinic database
            from sqlalchemy import text
            result = await session.execute(text("SELECT key, value FROM settings"))
            settings = {row.key: json.loads(row.value) if row.value else None for row in result}
            
            # Load license info
            license_result = await session.execute(text(
                "SELECT clinic_slug, plan, status, expires_at FROM license WHERE id = 1"
            ))
            license_row = license_result.first()
            
            # Load doctor hours
            hours_result = await session.execute(text(
                "SELECT weekday, start_min, end_min FROM doctor_hours WHERE doctor_id = 1"
            ))
            
            working_hours = {}
            for row in hours_result:
                working_hours[row.weekday] = WorkingHours(
                    open=time(row.start_min // 60, row.start_min % 60),
                    close=time(row.end_min // 60, row.end_min % 60),
                    closed=False,
                )
            
            # Add closed days (no hours entry = closed)
            for day in range(7):
                if day not in working_hours:
                    working_hours[day] = WorkingHours(open=time(9, 0), close=time(17, 30), closed=True)
            
            config = ClinicConfig(
                clinic_id=clinic_id,
                clinic_slug=license_row.clinic_slug if license_row else clinic_id,
                name=settings.get("clinic_name", "Clinic"),
                timezone=settings.get("timezone", "Asia/Kolkata"),
                whatsapp_number=settings.get("whatsapp_number"),
                voice_number=settings.get("voice_number"),
                clinic_address=settings.get("clinic_address"),
                clinic_phone=settings.get("clinic_phone"),
                clinic_email=settings.get("clinic_email"),
                default_fee_paise=settings.get("default_fee_paise", 50000),
                currency=settings.get("currency", "INR"),
                language=settings.get("language", "en"),
                google_review_url=settings.get("google_review_url"),
                working_hours=working_hours,
                reminder_24h_enabled=settings.get("reminder_24h_enabled", True),
                reminder_2h_enabled=settings.get("reminder_2h_enabled", True),
                followup_enabled=settings.get("followup_enabled", True),
                followup_days_after=settings.get("followup_days_after", 2),
                waitlist_offer_ttl_minutes=settings.get("waitlist_offer_ttl_minutes", 30),
                slot_hold_minutes=settings.get("slot_hold_minutes", 10),
                emergency_numbers=settings.get("emergency_numbers", ["108", "102", "112"]),
                license_plan=license_row.plan if license_row else "TRIAL",
                license_status=license_row.status if license_row else "active",
                license_expires_at=license_row.expires_at.isoformat() if license_row and license_row.expires_at else None,
                sarvam_api_key=os.getenv("SARVAM_API_KEY"),
                sarvam_speaker=os.getenv("SARVAM_SPEAKER", "kavya"),
                openai_api_key=os.getenv("OPENAI_API_KEY"),
                openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            )
            
            _config_cache[clinic_id] = config
            _cache_timestamps[clinic_id] = now
            return config
            
    except Exception as e:
        logger.error(f"Failed to load config for clinic {clinic_id}: {e}")
        # Return minimal config with defaults
        return ClinicConfig(clinic_id=clinic_id, clinic_slug=clinic_id, name="Clinic")

def invalidate_clinic_config_cache(clinic_id: str):
    """Invalidate cached config for a clinic."""
    _config_cache.pop(clinic_id, None)
    _cache_timestamps.pop(clinic_id, None)

# Global defaults (used as fallback)
DEFAULT_CONFIG = ClinicConfig(
    clinic_id="default",
    clinic_slug="default",
    name="Default Clinic",
)