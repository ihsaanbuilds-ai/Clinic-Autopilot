"""
No-Show Prediction API Routes
"""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id
from app.ml.nosh_model import (
    NoShowRisk, 
    RiskLevel, 
    nosh_predictor, 
    predict_noshow_for_appointment,
    batch_predict_noshow
)
from app.repo.appointments import list_appointments_for_date, get_todays_appointments

router = APIRouter(tags=["No-Show Prediction"])


# ==================== PYDANTIC MODELS ====================

class NoShowRiskResponse(BaseModel):
    appointment_id: int
    risk_score: float
    risk_level: str
    factors: Dict[str, float]
    recommendations: List[str]

class BatchPredictRequest(BaseModel):
    appointment_ids: List[int]
    date: Optional[date] = None


class NoShowStatsResponse(BaseModel):
    total_appointments: int
    risk_distribution: Dict[str, int]
    high_risk_count: int
    critical_count: int
    avg_risk_score: float
    top_risk_factors: Dict[str, float]


# ==================== ENDPOINTS ====================

@router.get("/nosh/predict/{appointment_id}", response_model=NoShowRiskResponse)
async def predict_appointment_noshow(
    appointment_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Predict no-show risk for a single appointment."""
    try:
        risk = await predict_noshow_for_appointment(appointment_id)
        return NoShowRiskResponse(
            appointment_id=risk.appointment_id,
            risk_score=risk.risk_score,
            risk_level=risk.risk_level.value,
            factors=risk.factors,
            recommendations=risk.recommendations,
        )
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Prediction failed: {str(e)}")


@router.post("/nosh/predict/batch", response_model=List[NoShowRiskResponse])
async def predict_batch_noshow(
    request: BatchPredictRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Predict no-show risk for multiple appointments."""
    if not request.appointment_ids:
        # If no IDs provided, use date
        date_to_check = request.date or date.today()
        appointments = await list_appointments_for_date(request.date or date.today(), clinic_id=clinic_id)
        appointment_ids = [a.id for a in appointments if a.status in ("confirmed", "booked")]
    else:
        appointment_ids = request.appointment_ids
    
    if not appointment_ids:
        return []
    
    results = await batch_predict_noshow(appointment_ids)
    
    return [
        NoShowRiskResponse(
            appointment_id=r.appointment_id,
            risk_score=r.risk_score,
            risk_level=r.risk_level.value,
            factors=r.factors,
            recommendations=r.recommendations,
        )
        for r in results
    ]


@router.get("/nosh/today", response_model=List[NoShowRiskResponse])
async def get_today_noshow_risks(
    clinic_id: str = Depends(require_clinic_id)
):
    """Get no-show risk for all today's appointments."""
    appointments = await get_todays_appointments(clinic_id)
    
    # Filter to confirmed/booked appointments
    confirmed = [a for a in appointments if a.status in ("confirmed", "booked")]
    
    if not confirmed:
        return []
    
    appointment_ids = [a.id for a in confirmed]
    risks = await batch_predict_noshow(appointment_ids)
    
    return [
        NoShowRiskResponse(
            appointment_id=r.appointment_id,
            risk_score=r.risk_score,
            risk_level=r.risk_level.value,
            factors=r.factors,
            recommendations=r.recommendations,
        )
        for r in risks
    ]


@router.get("/nosh/stats", response_model=NoShowStatsResponse)
async def get_noshow_stats(
    target_date: Optional[date] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get no-show statistics for a date."""
    if target_date is None:
        target_date = date.today()
    
    appointments = await list_appointments_for_date(target_date, clinic_id=clinic_id)
    
    if not appointments:
        return NoShowStatsResponse(
            total_appointments=0,
            risk_distribution={},
            high_risk_count=0,
            critical_count=0,
            avg_risk_score=0.0,
            top_risk_factors={}
        )
    
    # Get risk scores for all appointments
    appointment_ids = [a.id for a in appointments if a.status in ("confirmed", "booked")]
    risks = await batch_predict_noshow(appointment_ids)
    
    # Calculate statistics
    risk_distribution = {level.value: 0 for level in RiskLevel}
    factor_sums = {}
    factor_counts = {}
    
    for risk in risks:
        risk_distribution[risk.risk_level.value] += 1
        for factor, score in risk.factors.items():
            factor_sums[factor] = factor_sums.get(factor, 0) + score
            factor_counts[factor] = factor_counts.get(factor, 0) + 1
    
    avg_factors = {
        factor: round(factor_sums[factor] / factor_counts[factor], 1)
        for factor in factor_sums
    }
    
    high_risk = sum(1 for r in risks if r.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL))
    critical = sum(1 for r in risks if r.risk_level == RiskLevel.CRITICAL)
    avg_score = sum(r.risk_score for r in risks) / len(risks) if risks else 0
    
    return NoShowStatsResponse(
        total_appointments=len(appointments),
        risk_distribution=risk_distribution,
        high_risk_count=high_risk,
        critical_count=critical,
        avg_risk_score=round(avg_score, 1),
        top_risk_factors=dict(sorted(avg_factors.items(), key=lambda x: x[1], reverse=True)[:5])
    )


@router.get("/nosh/high-risk", response_model=List[NoShowRiskResponse])
async def get_high_risk_appointments(
    threshold: float = Query(60, ge=0, le=100),
    clinic_id: str = Depends(require_clinic_id),
    target_date: Optional[date] = None
):
    """Get appointments with risk score above threshold."""
    if target_date is None:
        target_date = date.today()
    
    appointments = await list_appointments_for_date(target_date, clinic_id=clinic_id)
    confirmed = [a for a in appointments if a.status in ("confirmed", "booked")]
    
    if not confirmed:
        return []
    
    appointment_ids = [a.id for a in confirmed]
    risks = await batch_predict_noshow(appointment_ids)
    
    # Filter by threshold
    high_risk = [r for r in risks if r.risk_score >= threshold]
    high_risk.sort(key=lambda x: x.risk_score, reverse=True)
    
    return [
        NoShowRiskResponse(
            appointment_id=r.appointment_id,
            risk_score=r.risk_score,
            risk_level=r.risk_level.value,
            factors=r.factors,
            recommendations=r.recommendations,
        )
        for r in high_risk
    ]


@router.get("/nosh/factor-definitions")
async def get_factor_definitions():
    """Get definitions of risk factors for UI display."""
    return {
        "factors": {
            "patient_history": {
                "name": "Patient History",
                "description": "Patient's historical no-show and cancellation rate",
                "weight": 30,
                "icon": "👤"
            },
            "appointment_timing": {
                "name": "Appointment Timing",
                "description": "Day of week, time of day, lead time until appointment",
                "weight": 20,
                "icon": "⏰"
            },
            "doctor_pattern": {
                "name": "Doctor Pattern",
                "description": "This doctor's historical no-show rate",
                "weight": 15,
                "icon": "👨‍⚕️"
            },
            "appointment_type": {
                "name": "Appointment Type",
                "description": "New patient vs follow-up, booking channel",
                "weight": 10,
                "icon": "📋"
            },
            "channel": {
                "name": "Booking Channel",
                "description": "How the appointment was booked (WhatsApp, voice, walk-in)",
                "weight": 10,
                "icon": "📱"
            },
            "patient_demographics": {
                "name": "Patient Demographics",
                "description": "Age, distance from clinic, etc.",
                "weight": 10,
                "icon": "👥"
            },
            "recent_cancellations": {
                "name": "Recent Cancellations",
                "description": "Cancellation pattern in last 30 days",
                "weight": 5,
                "icon": "🔄"
            }
        },
        "risk_levels": {
            "low": {"range": "0-30", "color": "green", "label": "Low Risk"},
            "medium": {"range": "31-60", "color": "yellow", "label": "Medium Risk"},
            "high": {"range": "61-80", "color": "orange", "label": "High Risk"},
            "critical": {"range": "81-100", "color": "red", "label": "Critical Risk"}
        }
    }


@router.post("/nosh/train")
async def train_model(
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Trigger model retraining (placeholder for future ML implementation).
    Currently uses rule-based model.
    """
    return {
        "message": "Model training initiated (rule-based model active)",
        "model_type": "rule-based",
        "version": "1.0",
        "note": "ML model training will be available in future version"
    }