"""Reviews repository - manages post-consultation reviews and ratings."""
from typing import List, Optional, Dict, Any
from datetime import datetime, date
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id
from app.domain.models import Review, PostConsultation

async def create_review(
    patient_id: int,
    appointment_id: int = None,
    rating: int = 0,
    comment: str = None,
    routed_public: bool = False,
    clinic_id: str = None
) -> Review:
    """Create a new review/rating."""
    review_id = await execute_insert(
        """
        INSERT INTO reviews 
            (patient_id, appointment_id, rating, comment, routed_public, created_at)
        VALUES (:patient_id, :appointment_id, :rating, :comment, :routed_public, NOW())
        RETURNING id
        """,
        {
            "patient_id": patient_id,
            "appointment_id": appointment_id,
            "rating": rating,
            "comment": comment,
            "routed_public": routed_public,
        },
        clinic_id
    )
    
    return await get_review(review_id, clinic_id)

async def get_review(review_id: int, clinic_id: str = None) -> Optional[Review]:
    """Get review by ID."""
    row = await fetch_one(
        "SELECT * FROM reviews WHERE id = :id",
        {"id": review_id},
        clinic_id
    )
    return Review(**row) if row else None

async def get_reviews_for_appointment(appointment_id: int, clinic_id: str = None) -> List[Review]:
    """Get all reviews for an appointment."""
    rows = await fetch_all(
        "SELECT * FROM reviews WHERE appointment_id = :appointment_id",
        {"appointment_id": appointment_id},
        clinic_id
    )
    return [Review(**row) for row in rows]

async def get_review_stats(clinic_id: str = None) -> Dict[str, Any]:
    """Get review statistics."""
    rows = await fetch_all(
        """
        SELECT rating, COUNT(*) as count
        FROM reviews
        GROUP BY rating
        ORDER BY rating
        """,
        {},
        clinic_id
    )
    
    total = sum(row["count"] for row in rows)
    avg_rating = sum(row["rating"] * row["count"] for row in rows) / total if total > 0 else 0
    public_count = await fetch_one(
        "SELECT COUNT(*) as count FROM reviews WHERE routed_public = true",
        {},
        clinic_id
    )
    
    return {
        "total_reviews": total,
        "average_rating": round(avg_rating, 1),
        "public_reviews": public_count["count"] if public_count else 0,
        "by_rating": {str(row["rating"]): row["count"] for row in rows},
    }

# Post-Consultation Follow-ups
async def create_post_consultation(
    appointment_id: int,
    patient_phone: str,
    patient_name: str,
    consultation_date: date,
    clinic_id: str = None
) -> PostConsultation:
    """Create a post-consultation follow-up record."""
    pc_id = await execute_insert(
        """
        INSERT INTO post_consultations 
            (appointment_id, patient_phone, patient_name, consultation_date, status, created_at)
        VALUES (:appointment_id, :patient_phone, :patient_name, :consultation_date, 'pending', NOW())
        RETURNING id
        """,
        {
            "appointment_id": appointment_id,
            "patient_phone": patient_phone,
            "patient_name": patient_name,
            "consultation_date": consultation_date,
        },
        clinic_id
    )
    
    return await get_post_consultation(pc_id, clinic_id)

async def get_post_consultation(pc_id: int, clinic_id: str = None) -> Optional[PostConsultation]:
    """Get post-consultation by ID."""
    row = await fetch_one(
        "SELECT * FROM post_consultations WHERE id = :id",
        {"id": pc_id},
        clinic_id
    )
    return PostConsultation(**row) if row else None

async def get_pending_post_consultations(days_ago: int, clinic_id: str = None) -> List[PostConsultation]:
    """Get post-consultations that need to be sent (for scheduler)."""
    target_date = (datetime.now() - timedelta(days=days_ago)).date()
    rows = await fetch_all(
        """
        SELECT pc.* FROM post_consultations pc
        JOIN appointments a ON pc.appointment_id = a.id
        WHERE pc.consultation_date = :target_date
        AND pc.status = 'pending'
        AND a.status IN ('confirmed', 'completed', 'arrived')
        """,
        {"target_date": target_date},
        clinic_id
    )
    return [PostConsultation(**row) for row in rows]

async def mark_followup_sent(pc_id: int, clinic_id: str = None) -> bool:
    """Mark follow-up as sent."""
    result = await execute(
        "UPDATE post_consultations SET status = 'sent', followup_sent_at = NOW() WHERE id = :id",
        {"id": pc_id},
        clinic_id
    )
    return result > 0

async def record_feedback(pc_id: int, feedback_score: int, clinic_id: str = None) -> bool:
    """Record patient feedback score (1-5)."""
    result = await execute(
        "UPDATE post_consultations SET feedback_score = :score, status = 'completed' WHERE id = :id",
        {"id": pc_id, "score": feedback_score},
        clinic_id
    )
    return result > 0

async def get_post_consultation_by_appointment(appointment_id: int, clinic_id: str = None) -> Optional[PostConsultation]:
    """Get post-consultation by appointment ID."""
    row = await fetch_one(
        "SELECT * FROM post_consultations WHERE appointment_id = :appointment_id",
        {"appointment_id": appointment_id},
        clinic_id
    )
    return PostConsultation(**row) if row else None