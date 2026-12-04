"""Slot search and availability logic."""
from typing import List, Optional, Dict, Any
from datetime import datetime, date, time, timedelta
from dataclasses import dataclass

from app.repo.doctors import get_clinic_working_hours, is_doctor_on_leave, get_doctor
from app.repo.appointments import check_slot_available, get_appointments_for_doctor_date
from app.repo.settings import is_date_blocked
from app.core.middleware import get_current_clinic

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

async def search_slots(
    doctor_id: int = None,
    target_date: date = None,
    from_min: int = None,
    to_min: int = None,
    specialty_hint: str = None,
    limit: int = 10,
    clinic_id: str = None
) -> List[SlotOption]:
    """Search for available appointment slots."""
    config = get_current_clinic()
    tz = config.timezone
    
    if target_date is None:
        target_date = datetime.now().date()
    
    # Get working hours for the clinic
    working_hours = await get_clinic_working_hours(clinic_id)
    day_hours = working_hours.get(target_date.weekday())
    
    if not day_hours or day_hours.closed:
        return []
    
    # Determine time range
    start_min = from_min if from_min is not None else (day_hours.open.hour * 60 + day_hours.open.minute)
    end_min = to_min if to_min is not None else (day_hours.close.hour * 60 + day_hours.close.minute)
    
    # Get doctors to search
    from app.repo.doctors import list_doctors
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    
    if doctor_id:
        doctors = [d for d in doctors if d.id == doctor_id]
    
    if specialty_hint:
        doctors = [d for d in doctors if specialty_hint.lower() in d.specialty.lower()]
    
    # Get booked slots for each doctor
    booked_slots = {}
    for doctor in doctors:
        appointments = await get_appointments_for_doctor_date(doctor.id, target_date, clinic_id)
        booked_slots[doctor.id] = {
            appt.starts_at.hour * 60 + appt.starts_at.minute
            for appt in appointments
        }
    
    # Generate available slots
    slots = []
    for doctor in doctors:
        doctor_booked = booked_slots.get(doctor.id, set())
        
        for minute in range(start_min, end_min, 30):  # 30-minute slots
            if minute in doctor_booked:
                continue
            
            # Check if slot is in the future
            slot_dt = datetime.combine(target_date, time(minute // 60, minute % 60))
            if slot_dt <= datetime.now():
                continue
            
            # Check date blocking
            if await is_date_blocked(doctor.id, target_date.isoformat(), clinic_id):
                continue
            
            # Check doctor leave
            if await is_doctor_on_leave(doctor.id, target_date, clinic_id):
                continue
            
            starts_at = slot_dt
            ends_at = slot_dt + timedelta(minutes=doctor.consult_minutes)
            
            slots.append(SlotOption(
                doctor_id=doctor.id,
                doctor_name=doctor.name,
                specialty=doctor.specialty,
                fee_paise=doctor.fee_paise,
                date=target_date.isoformat(),
                minutes=minute,
                starts_at=starts_at,
                ends_at=ends_at,
            ))
            
            if len(slots) >= limit:
                return slots
    
    return slots

async def get_available_slots_for_doctor(
    doctor_id: int,
    target_date: date,
    clinic_id: str = None
) -> List[str]:
    """Get available time slots as strings (HH:MM) for a doctor on a date."""
    slots = await search_slots(doctor_id=doctor_id, target_date=target_date, limit=100, clinic_id=clinic_id)
    return [f"{s.minutes // 60:02d}:{s.minutes % 60:02d}" for s in slots]

async def find_nearest_slots(
    doctor_id: int,
    target_date: date,
    requested_minutes: int,
    limit: int = 3,
    clinic_id: str = None
) -> List[SlotOption]:
    """Find nearest available slots to a requested time."""
    all_slots = await search_slots(doctor_id=doctor_id, target_date=target_date, limit=100, clinic_id=clinic_id)
    
    if not all_slots:
        return []
    
    # Sort by distance from requested time
    sorted_slots = sorted(all_slots, key=lambda s: abs(s.minutes - requested_minutes))
    return sorted_slots[:limit]

async def adjacent_slots(
    doctor_id: int,
    target_date: date,
    center_minutes: int,
    limit: int = 3,
    clinic_id: str = None
) -> List[SlotOption]:
    """Get slots adjacent to a center time (both before and after)."""
    all_slots = await search_slots(doctor_id=doctor_id, target_date=target_date, limit=100, clinic_id=clinic_id)
    
    if not all_slots:
        return []
    
    # Sort by distance from center
    sorted_slots = sorted(all_slots, key=lambda s: abs(s.minutes - center_minutes))
    return sorted_slots[:limit]

def minutes_to_time(minutes: int) -> str:
    """Convert minutes from midnight to HH:MM string."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"

def time_to_minutes(time_str: str) -> int:
    """Convert HH:MM string to minutes from midnight."""
    hour, minute = map(int, time_str.split(":"))
    return hour * 60 + minute

def parse_time_input(raw_time: str) -> Optional[int]:
    """Parse user time input (e.g., '10am', '2:30pm', '14:30') to minutes."""
    import re
    raw = raw_time.strip().lower().replace(".", "")
    match = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", raw)
    if not match:
        return None
    
    hours, minutes, meridiem = match.groups()
    hours = int(hours)
    minutes = int(minutes or 0)
    
    if meridiem == "pm" and hours < 12:
        hours += 12
    elif meridiem == "am" and hours == 12:
        hours = 0
    
    return hours * 60 + minutes