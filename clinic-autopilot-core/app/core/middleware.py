"""Multi-tenant middleware for clinic context extraction.

Extracts clinic_id from various sources:
- Subdomain: clinic1.api.clinic-autopilot.ai
- Header: X-Clinic-ID
- JWT token (for API auth)
- Path parameter: /api/clinics/{clinic_id}/...
"""
import re
from typing import Optional
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse
from starlette.types import ASGIApp
import logging

from app.core.config import load_clinic_config, ClinicConfig
from app.core.database import get_db_manager

logger = logging.getLogger(__name__)

# Context variable for current clinic
import contextvars
current_clinic: contextvars.ContextVar[Optional[ClinicConfig]] = contextvars.ContextVar("current_clinic", default=None)
current_clinic_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("current_clinic_id", default=None)

# Paths that don't require clinic context
PUBLIC_PATHS = {
    "/health",
    "/healthz",
    "/ready",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/webrtc-test",
}

# Paths that use clinic_id in path
CLINIC_PATH_PATTERN = re.compile(r"^/api/(?:clinics|voice|webhook)/([a-zA-Z0-9_-]+)")

class ClinicContextMiddleware(BaseHTTPMiddleware):
    """Middleware to extract and set clinic context for each request."""
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
    
    async def dispatch(self, request: Request, call_next):
        # Skip public paths
        if request.url.path in PUBLIC_PATHS or request.url.path.startswith("/static"):
            return await call_next(request)
        
        clinic_id = await self._extract_clinic_id(request)
        
        if not clinic_id:
            # For webhook endpoints, try to extract from payload
            if request.url.path.startswith("/api/webhook"):
                clinic_id = await self._extract_clinic_from_webhook(request)
            
            if not clinic_id:
                return JSONResponse(
                    {"error": "Clinic context required", "message": "Unable to determine clinic"},
                    status_code=400,
                )
        
        # Load clinic config
        try:
            config = await load_clinic_config(clinic_id)
        except Exception as e:
            logger.error(f"Failed to load config for clinic {clinic_id}: {e}")
            return JSONResponse(
                {"error": "Clinic not found", "message": f"Clinic {clinic_id} not configured"},
                status_code=404,
            )
        
        # Check clinic status
        if config.license_status not in ("active", "trial", "grace"):
            return JSONResponse(
                {"error": "Clinic suspended", "message": f"Clinic license is {config.license_status}"},
                status_code=403,
            )
        
        # Set context variables
        token_clinic = current_clinic.set(config)
        token_clinic_id = current_clinic_id.set(clinic_id)
        
        # Add to request state for easy access
        request.state.clinic_id = clinic_id
        request.state.clinic_config = config
        
        try:
            response = await call_next(request)
            return response
        finally:
            current_clinic.reset(token_clinic)
            current_clinic_id.reset(token_clinic_id)
    
    async def _extract_clinic_id(self, request: Request) -> Optional[str]:
        """Extract clinic ID from request."""
        
        # 1. Check X-Clinic-ID header (for API calls)
        clinic_id = request.headers.get("X-Clinic-ID")
        if clinic_id:
            return clinic_id
        
        # 2. Check subdomain (for clinic-specific domains)
        host = request.headers.get("host", "")
        if "." in host:
            subdomain = host.split(".")[0]
            if subdomain not in ("www", "api", "app", "admin", "localhost"):
                # Validate subdomain format (clinic slug)
                if re.match(r"^[a-z0-9-]+$", subdomain):
                    return subdomain
        
        # 3. Check path parameter (/api/clinics/{clinic_id}/...)
        match = CLINIC_PATH_PATTERN.match(request.url.path)
        if match:
            return match.group(1)
        
        # 4. Check query parameter (for webhooks)
        clinic_id = request.query_params.get("clinic_id")
        if clinic_id:
            return clinic_id
        
        # 5. Check JWT token (if auth is implemented)
        # auth_header = request.headers.get("Authorization")
        # if auth_header and auth_header.startswith("Bearer "):
        #     token = auth_header[7:]
        #     clinic_id = decode_clinic_from_token(token)
        #     if clinic_id:
        #         return clinic_id
        
        return None
    
    async def _extract_clinic_from_webhook(self, request: Request) -> Optional[str]:
        """Extract clinic ID from webhook payload (Exotel, WhatsApp, etc.)."""
        try:
            # For Exotel, the webhook URL includes clinic_id in path
            # /api/voice/{clinic_id}/process-call
            match = re.match(r"^/api/voice/([a-zA-Z0-9_-]+)/", request.url.path)
            if match:
                return match.group(1)
            
            # For WhatsApp webhooks, check the "to" number mapping
            # This would require a mapping from phone number to clinic_id
            body = await request.body()
            if body:
                import json
                payload = json.loads(body)
                # Try to extract from various webhook formats
                to_number = payload.get("To") or payload.get("to") or payload.get("destination")
                if to_number:
                    clinic_id = await self._lookup_clinic_by_phone(to_number)
                    if clinic_id:
                        return clinic_id
        except Exception as e:
            logger.debug(f"Could not extract clinic from webhook: {e}")
        
        return None
    
    async def _lookup_clinic_by_phone(self, phone_number: str) -> Optional[str]:
        """Look up clinic ID by phone number (WhatsApp or Voice)."""
        # This would query the control plane database
        # For now, return None - implement when control plane client is available
        return None

def get_current_clinic() -> Optional[ClinicConfig]:
    """Get the current clinic config from context."""
    return current_clinic.get()

def get_current_clinic_id() -> Optional[str]:
    """Get the current clinic ID from context."""
    return current_clinic_id.get()

def require_clinic_context() -> ClinicConfig:
    """Require clinic context, raise if not set."""
    config = current_clinic.get()
    if not config:
        raise RuntimeError("Clinic context not set. This function must be called within a request.")
    return config

def require_clinic_id() -> str:
    """Require clinic ID, raise if not set."""
    clinic_id = current_clinic_id.get()
    if not clinic_id:
        raise RuntimeError("Clinic ID not set. This function must be called within a request.")
    return clinic_id