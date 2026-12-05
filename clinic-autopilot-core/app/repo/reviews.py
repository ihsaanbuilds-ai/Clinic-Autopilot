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

async def mark_review_clicked(pc_id: int, clinic_id: str = None) -> bool:
    """Mark that patient clicked the Google Review link."""
    result = await execute(
        "UPDATE post_consultations SET review_clicked = true, review_clicked_at = NOW() WHERE id = :id",
        {"id": pc_id},
        clinic_id
    )
    return result > 0

async def mark_review_submitted(pc_id: int, clinic_id: str = None) -> bool:
    """Mark that patient submitted a Google Review."""
    result = await execute(
        "UPDATE post_consultations SET review_submitted = true, review_submitted_at = NOW() WHERE id = :id",
        {"id": pc_id},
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

async def get_post_consultations_stats(clinic_id: str = None) -> Dict[str, Any]:
    """Get detailed post-consultation statistics."""
    from app.repo.base import fetch_one
    
    stats = {}
    
    # Pending (awaiting send)
    pending = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'pending'",
        {}, clinic_id
    )
    stats["pending"] = pending["count"] if pending else 0
    
    # Sent (awaiting response)
    sent = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'sent'",
        {}, clinic_id
    )
    stats["sent"] = sent["count"] if sent else 0
    
    # Completed (feedback received)
    completed = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'completed'",
        {}, clinic_id
    )
    stats["completed"] = completed["count"] if completed else 0
    
    # Positive feedback (4-5)
    positive = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE feedback_score >= 4",
        {}, clinic_id
    )
    stats["positive_feedback"] = completed["count"] if completed else 0
    
    # Negative feedback (1-3)
    negative = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE feedback_score BETWEEN 1 AND 3",
        {}, clinic_id
    )
    stats["negative_feedback"] = negative["count"] if negative else 0
    
    # Review clicked
    clicked = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE review_clicked = true",
        {}, clinic_id
    )
    stats["review_clicked"] = clicked["count"] if clicked else 0
    
    # Review submitted
    submitted = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE review_submitted = true",
        {}, clinic_id
    )
    stats["review_submitted"] = submitted["count"] if submitted else 0
    
    # Conversion rate
    completed_count = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE status = 'completed'",
        {}, clinic_id
    )
    review_submitted = await fetch_one(
        "SELECT COUNT(*) as count FROM post_consultations WHERE review_submitted = true",
        {}, clinic_id
    )
    completed_count = completed_count["count"] if completed_count else 0
    submitted_count = submitted_count["count"] if submitted_count else 0
    
    stats["review_conversion_rate"] = round(
        (submitted_count / completed_count * 100) if completed_count > 0 else 0, 1
    )
    
    return stats