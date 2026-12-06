"""
No-Show Prediction Model

Predicts the likelihood of a patient missing their appointment.
Uses rule-based scoring (extensible to ML later).
"""
from typing import Dict, Any, List, Optional
from datetime import datetime, date, time, timedelta
from dataclasses import dataclass
from enum import Enum
import math

from app.repo.appointments import get_appointment
from app.repo.patients import get_patient_by_id
from app.repo.doctors import get_doctor
from app.core.middleware import get_current_clinic


class RiskLevel(Enum):
    LOW = "low"          # 0-30%
    MEDIUM = "medium"    # 31-60%
    HIGH = "high"        # 61-80%
    CRITICAL = "critical"  # 81-100%


@dataclass
class NoShowRisk:
    """No-show risk assessment for an appointment."""
    appointment_id: int
    risk_score: float  # 0-100
    risk_level: RiskLevel
    factors: Dict[str, float]  # factor_name -> contribution (0-100)
    recommendations: List[str]


class NoShowPredictor:
    """
    Predicts no-show probability for appointments.
    
    Factors considered:
    - Patient history (past no-shows, cancellations)
    - Appointment timing (day of week, time, how far in future)
    - Doctor/specialty patterns
    - Appointment type (new vs follow-up)
    - Communication channel (WhatsApp vs phone vs walk-in)
    - Weather (optional future enhancement)
    """
    
    # Base weights for each factor (sum = 100)
    WEIGHTS = {
        "patient_history": 30,      # Past no-show rate
        "appointment_timing": 20,   # Day/time/lead time
        "doctor_pattern": 15,       # Doctor's no-show rate
        "appointment_type": 10,     # New vs follow-up
        "channel": 10,              # Booking channel
        "patient_demographics": 10, # Age, distance (if available)
        "recent_cancellations": 5,  # Recent cancellation pattern
    }
    
    def __init__(self):
        pass
    
    async def predict(self, appointment_id: int, clinic_id: str = None) -> NoShowRisk:
        """Predict no-show risk for an appointment."""
        if clinic_id is None:
            clinic_id = get_current_clinic()
        
        # Get appointment details
        appointment = await get_appointment(appointment_id, clinic_id)
        if not appointment:
            raise ValueError(f"Appointment {appointment_id} not found")
        
        patient = await get_patient_by_id(appointment.patient_id, clinic_id)
        doctor = await get_doctor(appointment.doctor_id, clinic_id)
        
        # Calculate risk factors
        factors = {}
        
        # 1. Patient History (30% weight)
        patient_score = await self._score_patient_history(patient, clinic_id)
        factors["patient_history"] = patient_score
        
        # 2. Appointment Timing (20% weight)
        timing_score = self._score_appointment_timing(appointment)
        factors["appointment_timing"] = timing_score
        
        # 3. Doctor Pattern (15% weight)
        doctor_score = await self._score_doctor_pattern(doctor, clinic_id)
        factors["doctor_pattern"] = doctor_score
        
        # 4. Appointment Type (10% weight)
        type_score = self._score_appointment_type(appointment)
        factors["appointment_type"] = type_score
        
        # 5. Booking Channel (10% weight)
        channel_score = self._score_channel(appointment)
        factors["channel"] = channel_score
        
        # 6. Patient Demographics (10% weight)
        demo_score = self._score_demographics(patient, clinic_id)
        factors["patient_demographics"] = demo_score
        
        # 7. Recent Cancellations (5% weight)
        cancel_score = await self._score_recent_cancellations(patient, clinic_id)
        factors["recent_cancellations"] = cancel_score
        
        # Calculate weighted score
        risk_score = sum(
            factors[factor] * self.WEIGHTS[factor] / 100
            for factor in factors
        )
        
        risk_score = round(min(100, max(0, risk_score)), 1)
        risk_level = self._get_risk_level(risk_score)
        
        # Generate recommendations
        recommendations = self._generate_recommendations(factors, risk_level, appointment)
        
        return NoShowRisk(
            appointment_id=appointment_id,
            risk_score=risk_score,
            risk_level=risk_level,
            factors=factors,
            recommendations=recommendations,
        )
    
    async def _score_patient_history(self, patient: Any, clinic_id: str) -> float:
        """Score based on patient's historical no-show rate."""
        from app.repo.appointments import list_appointments_for_patient
        from app.repo.base import fetch_one
        
        if not patient:
            return 50  # Unknown patient = medium risk
        
        # Get patient's appointment history
        appointments = await list_appointments_for_patient(patient.id, clinic_id)
        
        if not appointments:
            return 30  # New patient = slightly elevated risk
        
        total = len(appointments)
        no_shows = sum(1 for a in appointments if a.status == "no_show")
        cancellations = sum(1 for a in appointments if a.status == "cancelled")
        
        no_show_rate = no_shows / total if total > 0 else 0
        cancel_rate = cancellations / total if total > 0 else 0
        
        # Score: 0-100 based on no-show rate
        # 0% no-show = 10, 50% no-show = 90
        score = min(100, no_show_rate * 180 + cancel_rate * 50)
        
        return score
    
    def _score_appointment_timing(self, appointment: Any) -> float:
        """Score based on appointment timing factors."""
        score = 0
        now = datetime.now()
        appt_time = appointment.starts_at
        
        # Lead time (days until appointment)
        lead_days = (appt_time.date() - now.date()).days
        
        if lead_days <= 0:
            score += 30  # Past due or today
        elif lead_days == 1:
            score += 20  # Tomorrow
        elif lead_days <= 3:
            score += 15  # 2-3 days
        elif lead_days <= 7:
            score += 10  # Within a week
        else:
            score += 5   # More than a week out
        
        # Day of week
        weekday = appt_time.weekday()  # 0=Monday
        if weekday == 5:  # Saturday
            score += 10
        elif weekday == 6:  # Sunday
            score += 15
        elif weekday == 0:  # Monday
            score += 5
        
        # Time of day
        hour = appt_time.hour
        if hour < 9 or hour > 17:
            score += 10  # Early morning or late evening
        elif 12 <= hour <= 14:
            score += 5   # Lunch time
        
        return min(100, score)
    
    async def _score_doctor_pattern(self, doctor: Any, clinic_id: str) -> float:
        """Score based on doctor's historical no-show rate."""
        if not doctor:
            return 50
        
        from app.repo.appointments import list_appointments_for_doctor_date
        from app.repo.base import fetch_one
        from datetime import date, timedelta
        
        # Get last 90 days of appointments for this doctor
        end_date = date.today()
        start_date = end_date - timedelta(days=90)
        
        row = await fetch_one(
            """
            SELECT 
                COUNT(*) as total,
                SUM(CASE WHEN status = 'no_show' THEN 1 ELSE 0 END) as no_shows,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) as cancellations
            FROM appointments
            WHERE doctor_id = :doctor_id
            AND starts_at::date BETWEEN :start_date AND :end_date
            AND status != 'draft'
            """,
            {"doctor_id": doctor.id, "start_date": start_date, "end_date": end_date},
            clinic_id
        )
        
        if not row or row["total"] == 0:
            return 30  # No history
        
        total = row["total"]
        no_show_rate = row["no_shows"] / total
        cancel_rate = row["cancellations"] / total
        
        # Normalize: clinic average ~10% no-show = score 30
        # Doctor with 20% no-show = score 60
        base_score = min(100, no_show_rate * 300 + (cancel_rate * 100))
        
        return base_score
    
    def _score_appointment_type(self, appointment: Any) -> float:
        """Score based on appointment type (new vs follow-up)."""
        # In production, would check appointment type field
        # For now, use source as proxy
        source = getattr(appointment, 'source', 'whatsapp')
        
        if source == "voice":
            return 30  # Voice bookings = more committed
        elif source == "whatsapp":
            return 40
        elif source == "admin":
            return 20  # Staff booked = more reliable
        return 50
    
    def _score_channel(self, appointment: Any) -> float:
        """Score based on booking channel."""
        # Same as appointment type for now
        return self._score_appointment_type(appointment)
    
    def _score_demographics(self, patient: Any, clinic_id: str) -> float:
        """Score based on patient demographics."""
        if not patient:
            return 50
        
        score = 50
        
        # Age factor (if available)
        # In production, would use patient.age
        # Younger patients (18-30) tend to no-show more
        # Older patients (65+) tend to no-show less
        
        # Distance factor (if available)
        # Patients farther away more likely to no-show
        
        return score
    
    async def _score_recent_cancellations(self, patient: Any, clinic_id: str) -> float:
        """Score based on recent cancellation pattern."""
        from app.repo.appointments import list_appointments_for_patient
        
        if not patient:
            return 50
        
        appointments = await list_appointments_for_patient(patient.id, clinic_id)
        
        # Check last 30 days
        cutoff = datetime.now() - timedelta(days=30)
        recent = [a for a in appointments if a.starts_at >= cutoff]
        
        if not recent:
            return 0
        
        cancellations = sum(1 for a in recent if a.status == "cancelled")
        cancel_rate = cancellations / len(recent)
        
        # Multiple recent cancellations = higher no-show risk
        return min(100, cancel_rate * 200)
    
    def _get_risk_level(self, score: float) -> RiskLevel:
        if score <= 30:
            return RiskLevel.LOW
        elif score <= 60:
            return RiskLevel.MEDIUM
        elif score <= 80:
            return RiskLevel.HIGH
        return RiskLevel.CRITICAL
    
    def _generate_recommendations(
        self, 
        factors: Dict[str, float], 
        risk_level: RiskLevel,
        appointment: Any
    ) -> List[str]:
        """Generate actionable recommendations based on risk factors."""
        recommendations = []
        
        if risk_level == RiskLevel.CRITICAL:
            recommendations.append("⚠️ CRITICAL: Double-confirm via WhatsApp + call 2 hours before")
            recommendations.append("📋 Add to priority waitlist for immediate backfill if cancelled")
        elif risk_level == RiskLevel.HIGH:
            recommendations.append("📱 Send WhatsApp reminder 24h + 2h before")
            recommendations.append("📞 Call patient 2h before if no WhatsApp confirmation")
        elif risk_level == RiskLevel.MEDIUM:
            recommendations.append("📱 Standard 24h + 2h WhatsApp reminders")
        else:
            recommendations.append("✅ Standard reminders sufficient")
        
        # Factor-specific recommendations
        if factors.get("patient_history", 0) > 70:
            recommendations.append("👤 Patient has high no-show history - consider overbooking")
        
        if factors.get("appointment_timing", 0) > 60:
            recommendations.append("⏰ Appointment timing is high-risk (weekend/late/short notice)")
        
        if factors.get("recent_cancellations", 0) > 50:
            recommendations.append("🔄 Patient cancelled recently - confirm attendance")
        
        if factors.get("doctor_pattern", 0) > 60:
            recommendations.append("👨‍⚕️ This doctor has higher no-show rate - extra confirmation needed")
        
        return recommendations


# Global predictor instance
nosh_predictor = NoShowPredictor()


async def predict_noshow_for_appointment(appointment_id: int, clinic_id: str = None) -> NoShowRisk:
    """Convenience function to predict no-show risk."""
    return await nosh_predictor.predict(appointment_id, clinic_id)


async def batch_predict_noshow(appointment_ids: List[int], clinic_id: str = None) -> List[NoShowRisk]:
    """Predict no-show risk for multiple appointments."""
    results = []
    for appt_id in appointment_ids:
        try:
            risk = await nosh_predictor.predict(appt_id, clinic_id)
            results.append(risk)
        except Exception as e:
            print(f"Error predicting for appointment {appt_id}: {e}")
    return results