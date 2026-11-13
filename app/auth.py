import hmac
import os
from fastapi import Header, HTTPException, Query

ADMIN_SECRET = os.getenv("ADMIN_SECRET", "").strip()

def verify_admin(x_admin_secret: str | None = Header(default=None), admin_token: str | None = Query(default=None)) -> bool:
    secret = (ADMIN_SECRET or "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="Admin authentication not configured")
    provided = (x_admin_secret or admin_token or "").strip()
    if not provided or not hmac.compare_digest(provided, secret):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return True
