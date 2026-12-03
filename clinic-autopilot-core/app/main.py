"""Multi-tenant Clinic Autopilot Core - FastAPI Application.

This is the per-clinic worker that runs in its own container.
Each instance handles one clinic's WhatsApp, Voice, Scheduling, and Reminders.
"""
import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from zoneinfo import ZoneInfo

from app.core.database import init_db_manager, shutdown_db_manager, get_db_manager
from app.core.middleware import ClinicContextMiddleware
from app.core.config import get_current_clinic, require_clinic_id

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Import API routes
from app.api.routes import router as api_router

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