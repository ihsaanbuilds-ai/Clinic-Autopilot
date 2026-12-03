"""Doctor repository - manages doctors, hours, and leaves."""
from typing import List, Optional, Dict, Any
from datetime import date, time
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import Doctor, DoctorHours, DoctorLeave, WorkingHours

async def list_doctors(active_only: bool = True, clinic_id: str = None) -> List[Doctor]:
    """List all doctors for the clinic."""
    query = "SELECT * FROM doctors WHERE 1=1"
    params = {}
    if active_only:
        query += " AND active = true"
    query += " ORDER BY id"
    
    rows = await fetch_all(query, params, clinic_id)
    return [Doctor(**row) for row in rows]

async def get_doctor(doctor_id: int, clinic_id: str = None) -> Optional[Doctor]:
    """Get a single doctor by ID."""
    row = await fetch_one(
        "SELECT * FROM doctors WHERE id = :id",
        {"id": doctor_id},
        clinic_id
    )
    return Doctor(**row) if row else None

async def create_doctor(
    name: str,
    specialty: str,
    fee_paise: int,
    consult_minutes: int = 15,
    phone: str = None,
    clinic_id: str = None
) -> Doctor:
    """Create a new doctor."""
    doctor_id = await execute_insert(
        """
        INSERT INTO doctors (name, specialty, fee_paise, consult_minutes, phone, active, created_at)
        VALUES (:name, :specialty, :fee_paise, :consult_minutes, :phone, true, NOW())
        RETURNING id
        """,
        {
            "name": name,
            "specialty": specialty,
            "fee_paise": fee_paise,
            "consult_minutes": consult_minutes,
            "phone": phone,
        },
        clinic_id
    )
    return await get_doctor(doctor_id, clinic_id)

async def update_doctor(doctor_id: int, updates: Dict[str, Any], clinic_id: str = None) -> Optional[Doctor]:
    """Update a doctor."""
    if not updates:
        return await get_doctor(doctor_id, clinic_id)
    
    set_clause = ", ".join([f"{k} = :{k}" for k in updates.keys()])
    params = {"id": doctor_id, **updates}
    
    await execute(
        f"UPDATE doctors SET {set_clause} WHERE id = :id",
        params,
        clinic_id
    )
    return await get_doctor(doctor_id, clinic_id)

async def delete_doctor(doctor_id: int, clinic_id: str = None) -> bool:
    """Soft delete a doctor (set active = false)."""
    result = await execute(
        "UPDATE doctors SET active = false WHERE id = :id",
        {"id": doctor_id},
        clinic_id
    )
    return result > 0

# Doctor Hours
async def get_doctor_hours(doctor_id: int, clinic_id: str = None) -> List[DoctorHours]:
    """Get working hours for a doctor."""
    rows = await fetch_all(
        "SELECT * FROM doctor_hours WHERE doctor_id = :doctor_id ORDER BY weekday",
        {"doctor_id": doctor_id},
        clinic_id
    )
    return [DoctorHours(**row) for row in rows]

async def set_doctor_hours(
    doctor_id: int,
    hours: List[Dict[str, Any]],  # [{weekday, start_time, end_time, closed}]
    clinic_id: str = None
) -> List[DoctorHours]:
    """Replace all working hours for a doctor."""
    # Delete existing
    await execute(
        "DELETE FROM doctor_hours WHERE doctor_id = :doctor_id",
        {"doctor_id": doctor_id},
        clinic_id
    )
    
    # Insert new
    for h in hours:
        if h.get("closed"):
            continue
        start_min = h["start_time"].hour * 60 + h["start_time"].minute if isinstance(h["start_time"], time) else h["start_min"]
        end_min = h["end_time"].hour * 60 + h["end_time"].minute if isinstance(h["end_time"], time) else h["end_min"]
        
        await execute_insert(
            """
            INSERT INTO doctor_hours (doctor_id, weekday, start_min, end_min)
            VALUES (:doctor_id, :weekday, :start_min, :end_min)
            """,
            {"doctor_id": doctor_id, "weekday": h["weekday"], "start_min": start_min, "end_min": end_min},
            clinic_id
        )
    
    return await get_doctor_hours(doctor_id, clinic_id)

async def get_clinic_working_hours(clinic_id: str = None) -> Dict[int, WorkingHours]:
    """Get combined working hours for all active doctors (earliest open, latest close per day)."""
    rows = await fetch_all(
        """
        SELECT dh.weekday, MIN(dh.start_min) as start_min, MAX(dh.end_min) as end_min
        FROM doctor_hours dh
        JOIN doctors d ON dh.doctor_id = d.id
        WHERE d.active = true
        GROUP BY dh.weekday
        ORDER BY dh.weekday
        """,
        {},
        clinic_id
    )
    
    working_hours = {}
    for row in rows:
        working_hours[row["weekday"]] = WorkingHours(
            open=time(row["start_min"] // 60, row["start_min"] % 60),
            close=time(row["end_min"] // 60, row["end_min"] % 60),
            closed=False,
        )
    
    # Add closed days
    for day in range(7):
        if day not in working_hours:
            working_hours[day] = WorkingHours(open=time(9, 0), close=time(17, 30), closed=True)
    
    return working_hours

# Doctor Leaves
async def get_doctor_leaves(doctor_id: int, clinic_id: str = None) -> List[DoctorLeave]:
    """Get all leaves for a doctor."""
    rows = await fetch_all(
        "SELECT * FROM doctor_leaves WHERE doctor_id = :doctor_id ORDER BY start_date",
        {"doctor_id": doctor_id},
        clinic_id
    )
    return [DoctorLeave(**row) for row in rows]

async def add_doctor_leave(
    doctor_id: int,
    start_date: date,
    end_date: date,
    reason: str = None,
    clinic_id: str = None
) -> DoctorLeave:
    """Add a leave period for a doctor."""
    leave_id = await execute_insert(
        """
        INSERT INTO doctor_leaves (doctor_id, start_date, end_date, reason, created_at)
        VALUES (:doctor_id, :start_date, :end_date, :reason, NOW())
        RETURNING id
        """,
        {"doctor_id": doctor_id, "start_date": start_date, "end_date": end_date, "reason": reason},
        clinic_id
    )
    row = await fetch_one("SELECT * FROM doctor_leaves WHERE id = :id", {"id": leave_id}, clinic_id)
    return DoctorLeave(**row)

async def remove_doctor_leave(leave_id: int, clinic_id: str = None) -> bool:
    """Remove a leave period."""
    result = await execute(
        "DELETE FROM doctor_leaves WHERE id = :id",
        {"id": leave_id},
        clinic_id
    )
    return result > 0

async def is_doctor_on_leave(doctor_id: int, check_date: date, clinic_id: str = None) -> bool:
    """Check if a doctor is on leave on a specific date."""
    row = await fetch_one(
        """
        SELECT 1 FROM doctor_leaves 
        WHERE doctor_id = :doctor_id 
        AND start_date <= :check_date 
        AND end_date >= :check_date
        LIMIT 1
        """,
        {"doctor_id": doctor_id, "check_date": check_date},
        clinic_id
    )
    return row is not None