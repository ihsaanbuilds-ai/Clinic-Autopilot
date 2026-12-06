"""Multi-tenant Clinic Autopilot Core - FastAPI Application.

This is the per-clinic worker that runs in its own container.
Each instance handles one clinic's WhatsApp, Voice, Scheduling, and Reminders.
"""
import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from zoneinfo import ZoneInfo

from app.core.database import init_db_manager, shutdown_db_manager, get_db_manager
from app.core.middleware import ClinicContextMiddleware
from app.core.middleware import get_current_clinic, require_clinic_id

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Import API routes
from app.api.routes import router as api_router
from app.api.doctor_routes import router as doctor_router
from app.api.patient_routes import router as patient_router
from app.api.billing_routes import router as billing_router
from app.api.pstn.routes import router as pstn_router
from app.api.nosh.routes import router as nosh_router
from app.api.prescription_routes import router as prescription_router

# Import WebRTC voice
from app.channels.webrtc_voice import voice_handler
from aiortc import RTCSessionDescription

# Scheduler instance
scheduler = AsyncIOScheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting Clinic Autopilot Core")
    await init_db_manager()
    
    # Get clinic config for timezone
    clinic_id = os.getenv("CLINIC_ID")
    if clinic_id:
        try:
            config = await get_current_clinic()
            tz = ZoneInfo(config.timezone)
        except:
            tz = ZoneInfo("Asia/Kolkata")
    else:
        tz = ZoneInfo("Asia/Kolkata")
    
    # Initialize scheduler with clinic timezone
    scheduler.configure(timezone=tz)
    
    # Add scheduled jobs
    add_scheduled_jobs(clinic_id, tz)
    scheduler.start()
    logger.info(f"Scheduler started with timezone {tz}")
    
    logger.info("Clinic Autopilot Core started")
    yield
    
    # Shutdown
    logger.info("Shutting down Clinic Autopilot Core")
    scheduler.shutdown()
    await shutdown_db_manager()
    logger.info("Clinic Autopilot Core stopped")

def add_scheduled_jobs(clinic_id: str, tz: ZoneInfo):
    """Add recurring scheduled jobs for the clinic."""
    if not clinic_id:
        return
    
    # Morning doctor briefing at 7:30 AM
    scheduler.add_job(
        run_doctor_briefing,
        CronTrigger(hour=7, minute=30, timezone=tz),
        args=[clinic_id],
        id="doctor_briefing",
        replace_existing=True,
    )
    
    # 24h reminders at 8:00 AM
    scheduler.add_job(
        run_24h_reminders,
        CronTrigger(hour=8, minute=0, timezone=tz),
        args=[clinic_id],
        id="reminders_24h",
        replace_existing=True,
    )
    
    # 2h reminders every 30 minutes during clinic hours (8 AM - 7 PM)
    scheduler.add_job(
        run_2h_reminders,
        CronTrigger(hour="8-19", minute="0,30", timezone=tz),
        args=[clinic_id],
        id="reminders_2h",
        replace_existing=True,
    )
    
    # Post-consult follow-ups at 11:00 AM
    scheduler.add_job(
        run_followups,
        CronTrigger(hour=11, minute=0, timezone=tz),
        args=[clinic_id],
        id="followups",
        replace_existing=True,
    )
    
    # Sweep completed appointments every hour
    scheduler.add_job(
        run_sweep_completed,
        CronTrigger(minute=0, timezone=tz),
        args=[clinic_id],
        id="sweep_completed",
        replace_existing=True,
    )
    
    # Process expired waitlist offers every 5 minutes
    scheduler.add_job(
        run_waitlist_expiry,
        CronTrigger(minute="*/5", timezone=tz),
        args=[clinic_id],
        id="waitlist_expiry",
        replace_existing=True,
    )
    
    # No-show prediction at 6:00 AM (before clinic opens)
    scheduler.add_job(
        run_noshow_prediction,
        CronTrigger(hour=6, minute=0, timezone=tz),
        args=[clinic_id],
        id="noshow_prediction",
        replace_existing=True,
    )
    
    # Follow-up reminders at 10:00 AM (for patients who didn't respond to yesterday's follow-up)
    scheduler.add_job(
        run_followup_reminders,
        CronTrigger(hour=10, minute=0, timezone=tz),
        args=[clinic_id],
        id="followup_reminders",
        replace_existing=True,
    )

async def run_doctor_briefing(clinic_id: str):
    """Send morning briefing to doctors via WhatsApp."""
    try:
        from app.repo.appointments import get_todays_appointments
        from app.repo.doctors import list_doctors
        from app.channels.whatsapp import send_whatsapp_message
        from app.assistant.replies import morning_briefing
        from datetime import date
        
        appointments = await get_todays_appointments(clinic_id)
        doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
        
        for doctor in doctors:
            doctor_appts = [a for a in appointments if a.doctor_id == doctor.id]
            if doctor.phone:
                briefing = morning_briefing(doctor_appts, date.today().isoformat())
                await send_whatsapp_message(doctor.phone, briefing, clinic_id)
        
        logger.info(f"Doctor briefing sent for clinic {clinic_id}")
    except Exception as e:
        logger.error(f"Doctor briefing failed: {e}")

async def run_24h_reminders(clinic_id: str):
    """Send 24-hour advance reminders."""
    try:
        from app.domain.reminders import dispatch_24h_reminders
        result = await dispatch_24h_reminders(clinic_id)
        logger.info(f"24h reminders: {result}")
    except Exception as e:
        logger.error(f"24h reminders failed: {e}")

async def run_2h_reminders(clinic_id: str):
    """Send 2-hour same-day reminders."""
    try:
        from app.domain.reminders import dispatch_2h_reminders
        result = await dispatch_2h_reminders(clinic_id)
        logger.info(f"2h reminders: {result}")
    except Exception as e:
        logger.error(f"2h reminders failed: {e}")

async def run_followups(clinic_id: str):
    """Send post-consultation follow-ups."""
    try:
        from app.domain.followup import dispatch_followups
        result = await dispatch_followups(2, clinic_id)
        logger.info(f"Follow-ups: {result}")
    except Exception as e:
        logger.error(f"Follow-ups failed: {e}")

async def run_sweep_completed(clinic_id: str):
    """Mark past appointments as completed."""
    try:
        from app.repo.appointments import sweep_completed_appointments
        ids = await sweep_completed_appointments(clinic_id)
        if ids:
            logger.info(f"Swept {len(ids)} completed appointments")
    except Exception as e:
        logger.error(f"Sweep completed failed: {e}")

async def run_waitlist_expiry(clinic_id: str):
    """Process expired waitlist offers."""
    try:
        from app.domain.waitlist import process_waitlist_expiry
        results = await process_waitlist_expiry(clinic_id)
        if results:
            logger.info(f"Processed {len(results)} waitlist expiries")
    except Exception as e:
        logger.error(f"Waitlist expiry failed: {e}")

async def run_followup_reminders(clinic_id: str):
    """Send follow-up reminders to patients who haven't responded within 24h."""
    try:
        from app.domain.followup import send_followup_reminders
        result = await send_followup_reminders(clinic_id)
        logger.info(f"Follow-up reminders: {result}")
    except Exception as e:
        logger.error(f"Follow-up reminders failed: {e}")

async def run_noshow_prediction(clinic_id: str):
    """Run no-show prediction for today's appointments and auto-promote waitlist for high-risk slots."""
    try:
        from app.ml.nosh_model import batch_predict_noshow
        from app.repo.appointments import get_todays_appointments
        from app.domain.waitlist import promote_waitlist_for_slot
        from datetime import date
        
        # Get today's confirmed appointments
        appointments = await get_todays_appointments(clinic_id)
        confirmed = [a for a in appointments if a.status in ("confirmed", "booked")]
        
        if not confirmed:
            logger.info(f"No appointments today for clinic {clinic_id}")
            return
        
        # Get risk scores
        appointment_ids = [a.id for a in confirmed]
        risks = await batch_predict_noshow(appointment_ids, clinic_id)
        
        promoted_count = 0
        high_risk_count = 0
        
        for risk in risks:
            if risk.risk_score >= 60:  # HIGH or CRITICAL risk
                high_risk_count += 1
                # Try to promote waitlist for this slot
                appt = next((a for a in confirmed if a.id == risk.appointment_id), None)
                if appt:
                    result = await promote_waitlist_for_slot(
                        appt.doctor_id,
                        appt.starts_at.date(),
                        appt.starts_at.strftime("%H:%M"),
                        clinic_id
                    )
                    if result:
                        promoted_count += 1
                        logger.info(f"Auto-promoted waitlist for high-risk appointment {risk.appointment_id}")
        
        logger.info(f"No-show prediction complete: {len(risks)} appointments scored, {high_risk_count} high-risk, {promoted_count} waitlist promotions")
    except Exception as e:
        logger.error(f"No-show prediction failed: {e}")

app = FastAPI(
    title="Clinic Autopilot Core",
    description="Multi-tenant AI Receptionist for Clinics - Per-clinic worker",
    version="2.0.0",
    lifespan=lifespan,
)

# Add middleware
app.add_middleware(ClinicContextMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API routes
app.include_router(api_router, prefix="/api")
app.include_router(doctor_router, prefix="/api")
app.include_router(patient_router, prefix="/api")
app.include_router(billing_router, prefix="/api")
app.include_router(pstn_router, prefix="/api")
app.include_router(nosh_router, prefix="/api")
app.include_router(prescription_router)  # Already has /api/prescriptions prefix

# Include WebRTC voice routes (from aiohttp app)
# Mount WebRTC test page
@app.get("/webrtc-test", response_class=HTMLResponse)
async def webrtc_test_page():
    """Serve WebRTC voice test page."""
    with open("app/templates/webrtc_test.html", "r") as f:
        return HTMLResponse(content=f.read())

@app.get("/doctor", response_class=HTMLResponse)
async def doctor_dashboard_page():
    """Serve Doctor Dashboard - Agent-driven, voice-first interface."""
    with open("app/templates/doctor/dashboard.html", "r") as f:
        return HTMLResponse(content=f.read())

@app.get("/doctor/analytics", response_class=HTMLResponse)
async def doctor_analytics_page():
    """Serve Doctor Analytics Dashboard."""
    with open("app/templates/doctor/analytics.html", "r") as f:
        return HTMLResponse(content=f.read())

@app.get("/patient", response_class=HTMLResponse)
async def patient_portal_page():
    """Serve Patient Portal - Self-service portal for patients."""
    with open("app/templates/patient/index.html", "r") as f:
        return HTMLResponse(content=f.read())

# WebRTC API endpoints
@app.post("/api/webrtc/start-call")
async def webrtc_start_call(request: Request, clinic_id: str = Depends(require_clinic_id)):
    """Initiate an outbound WebRTC call."""
    data = await request.json()
    session = await voice_handler.create_session(clinic_id, data.get("caller_id", "web_user"))
    
    offer = await session.pc.createOffer()
    await session.pc.setLocalDescription(offer)
    
    return {
        "session_id": session.session_id,
        "sdp": session.pc.localDescription.sdp,
        "type": session.pc.localDescription.type
    }

@app.post("/api/webrtc/answer")
async def webrtc_answer(request: Request, clinic_id: str = Depends(require_clinic_id)):
    """Handle answer from callee."""
    data = await request.json()
    session_id = data.get("session_id")
    session = voice_handler.sessions.get(session_id)
    
    if session:
        await session.pc.setRemoteDescription(
            RTCSessionDescription(sdp=data["sdp"], type=data["type"])
        )
        return {"status": "ok"}
    
    return JSONResponse({"error": "Session not found"}, status_code=404)

@app.get("/api/webrtc/ice-servers")
async def webrtc_ice_servers():
    """Return STUN/TURN server configuration."""
    return {
        "iceServers": [
            {"urls": "stun:stun.l.google.com:19302"},
            {"urls": "stun:stun1.l.google.com:19302"},
        ]
    }

# WebSocket signaling endpoint
@app.websocket("/api/webrtc/signaling")
async def webrtc_signaling(websocket):
    """WebSocket endpoint for WebRTC signaling."""
    from app.core.middleware import get_current_clinic
    import json
    
    # Extract clinic_id from query params
    clinic_id = websocket.query_params.get("clinic_id", "default")
    
    # Accept connection
    await websocket.accept()
    
    session_id = None
    
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            msg_type = msg.get("type")
            
            if msg_type == "offer":
                result = await voice_handler.handle_offer(
                    msg.get("session_id", ""),
                    msg
                )
                await websocket.send_json({
                    "type": "answer",
                    "session_id": result["session_id"],
                    "sdp": result["sdp"],
                    "type": result["type"]
                })
                session_id = result["session_id"]
            
            elif msg_type == "ice-candidate":
                await voice_handler.handle_ice_candidate(
                    msg.get("session_id"),
                    msg.get("candidate")
                )
            
            elif msg_type == "hangup":
                if session_id:
                    await voice_handler.end_session(session_id)
                break
            
            elif msg_type == "transcript":
                session = voice_handler.sessions.get(session_id)
                if session:
                    await voice_handler.process_caller_text(
                        session,
                        msg.get("text", "")
                    )
                    
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except:
            pass
    finally:
        if session_id:
            await voice_handler.end_session(session_id)


# Health check endpoints (no clinic context required)
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "clinic-autopilot-core"}

@app.get("/healthz")
async def healthz():
    return {"status": "ok"}

@app.get("/ready")
async def readiness_check():
    """Check if service is ready to handle requests."""
    clinic_id = os.getenv("CLINIC_ID")
    if not clinic_id:
        return JSONResponse(
            {"status": "not_ready", "reason": "CLINIC_ID not set"},
            status_code=503,
        )
    
    db_manager = get_db_manager()
    healthy = await db_manager.health_check(clinic_id)
    
    if healthy:
        return {"status": "ready", "clinic_id": clinic_id}
    else:
        return JSONResponse(
            {"status": "not_ready", "reason": "Database unhealthy", "clinic_id": clinic_id},
            status_code=503,
        )

# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "message": str(exc)},
    )

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)