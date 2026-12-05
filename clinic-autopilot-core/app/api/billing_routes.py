"""
Billing & Payments API Routes - Razorpay integration for payments.

Endpoints for:
- Invoice creation and management
- Payment link generation
- UPI QR code generation
- Razorpay webhook handling
- Payment reconciliation
- Refund processing
"""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request, Query, Body
from pydantic import BaseModel, Field

from app.core.middleware import require_clinic_id, require_clinic_context, get_current_clinic
from app.repo.invoices import (
    create_invoice, get_invoice, finalize_invoice, mark_invoice_paid,
    list_invoices_for_patient, get_outstanding_invoices
)
from app.repo.appointments import get_appointment
from app.repo.patients import get_patient_by_id
from app.services.billing import (
    BillingService, create_invoice_for_appointment,
    send_invoice_with_payment_link, run_payment_reminders
)
from app.channels.whatsapp import send_whatsapp_message

router = APIRouter(prefix="/api/billing", tags=["Billing & Payments"])

# ==================== PYDANTIC MODELS ====================

class InvoiceItem(BaseModel):
    description: str
    quantity: int = 1
    unit_price: Decimal
    gst_rate: Decimal = Decimal("0.18")
    hsn_code: Optional[str] = None

class InvoiceCreateRequest(BaseModel):
    appointment_id: int
    items: List[InvoiceItem]
    notes: Optional[str] = None

class InvoiceResponse(BaseModel):
    id: int
    invoice_number: str
    appointment_id: int
    patient_id: int
    doctor_id: int
    items: List[Dict[str, Any]]
    subtotal: float
    gst_rate: float
    gst_amount: float
    total: float
    status: str
    issued_at: Optional[datetime]
    paid_at: Optional[datetime]
    payment_link_id: Optional[str]
    created_at: datetime

class PaymentLinkRequest(BaseModel):
    invoice_id: int
    patient_name: str
    patient_phone: str
    patient_email: Optional[str] = None
    description: Optional[str] = None

class PaymentLinkResponse(BaseModel):
    payment_link_id: str
    short_url: str
    amount: float
    currency: str
    expire_at: Optional[int]

class UPIQRResponse(BaseModel):
    upi_string: str
    qr_code_url: str
    amount: float
    invoice_id: int

class RefundRequest(BaseModel):
    payment_id: str
    amount: Optional[float] = None
    reason: str = "Patient request"

class RefundResponse(BaseModel):
    success: bool
    refund_id: Optional[str] = None
    amount: Optional[float] = None
    status: Optional[str] = None
    message: Optional[str] = None

class WebhookEvent(BaseModel):
    event: str
    payload: Dict[str, Any]

# ==================== INVOICE ENDPOINTS ====================

@router.post("/invoices", response_model=InvoiceResponse)
async def create_invoice_endpoint(
    request: InvoiceCreateRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Create a new invoice for an appointment."""
    invoice = await create_invoice_for_appointment(
        appointment_id=request.appointment_id,
        items=[item.dict() for item in request.items],
        clinic_id=clinic_id
    )
    return invoice

@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
async def get_invoice_endpoint(
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get invoice by ID."""
    invoice = await get_invoice(invoice_id, clinic_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    return invoice

@router.get("/invoices")
async def list_invoices(
    patient_phone: Optional[str] = None,
    patient_id: Optional[int] = None,
    status: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    limit: int = 50,
    clinic_id: str = Depends(require_clinic_id)
):
    """List invoices with filters."""
    from app.repo.invoices import list_invoices_for_patient
    
    if patient_phone:
        from app.repo.patients import get_patient_by_phone
        patient = await get_patient_by_phone(patient_phone, clinic_id)
        if not patient:
            raise HTTPException(404, "Patient not found")
        patient_id = patient.id
    elif not patient_id:
        raise HTTPException(400, "Either patient_phone or patient_id required")
    
    invoices = await list_invoices_for_patient(
        patient_id=patient_id,
        clinic_id=clinic_id,
        status=status,
        limit=limit
    )
    
    return {"invoices": invoices, "count": len(invoices)}

@router.post("/invoices/{invoice_id}/finalize")
async def finalize_invoice_endpoint(
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Finalize a draft invoice (mark as issued)."""
    success = await finalize_invoice(invoice_id, clinic_id)
    if not success:
        raise HTTPException(400, "Invoice not found or already finalized")
    return {"success": True, "message": "Invoice finalized"}

@router.post("/invoices/{invoice_id}/send")
async def send_invoice_with_payment_link(
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Send invoice with payment link via WhatsApp."""
    result = await send_invoice_with_payment_link(invoice_id, clinic_id)
    return result

@router.get("/invoices/{invoice_id}/payment-link")
async def get_payment_link(
    invoice_id: int,
    patient_name: str = Query(...),
    patient_phone: str = Query(...),
    patient_email: Optional[str] = None,
    description: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Generate payment link for an invoice."""
    from app.services.billing import BillingService
    
    invoice = await get_invoice(invoice_id, clinic_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    
    if invoice["status"] not in ("draft", "issued"):
        raise HTTPException(400, "Invoice not eligible for payment link")
    
    billing = BillingService()
    payment_link = await billing.create_payment_link(
        invoice_id=invoice_id,
        amount_paise=int(invoice["total"] * 100),
        patient_name=patient_name,
        patient_phone=patient_phone,
        patient_email=patient_email,
        description=description or f"Payment for invoice {invoice['invoice_number']}",
        clinic_id=clinic_id
    )
    
    return payment_link

@router.get("/invoices/{invoice_id}/upi-qr", response_model=UPIQRResponse)
async def get_upi_qr_code(
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Generate UPI QR code for an invoice."""
    from app.services.billing import BillingService
    
    invoice = await get_invoice(invoice_id, clinic_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    
    billing = BillingService()
    qr_data = await billing.create_upi_qr_code(
        amount_paise=int(invoice["total"] * 100),
        invoice_id=invoice_id,
        clinic_id=clinic_id
    )
    
    return qr_data

@router.post("/invoices/{invoice_id}/send-reminder")
async def send_payment_reminder_endpoint(
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Send payment reminder for an invoice."""
    billing = BillingService()
    result = await billing.send_payment_reminder(invoice_id, clinic_id)
    return result

# ==================== PAYMENT ENDPOINTS ====================

@router.post("/payments/refund", response_model=RefundResponse)
async def process_refund(
    request: RefundRequest,
    clinic_id: str = Depends(require_clinic_id)
):
    """Process a refund for a payment."""
    from app.services.billing import BillingService
    
    billing = BillingService()
    result = await billing.process_refund(
        payment_id=request.payment_id,
        amount=request.amount,
        reason=request.reason,
        clinic_id=clinic_id
    )
    
    return result

# ==================== WEBHOOK ENDPOINTS ====================

@router.post("/webhooks/razorpay")
async def razorpay_webhook(
    request: Request,
    clinic_id: str = Depends(require_clinic_id)
):
    """
    Handle Razorpay webhook events.
    
    Events handled:
    - payment.captured
    - payment.failed
    - payment.refunded
    - payment_link.paid
    - payment_link.expired
    - refund.created
    - refund.processed
    """
    from app.services.billing import BillingService
    
    # Get raw body for signature verification
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    
    billing = BillingService()
    
    # Verify signature
    if not await billing.verify_webhook_signature(body, signature):
        logger.warning("Invalid Razorpay webhook signature")
        raise HTTPException(400, "Invalid signature")
    
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON")
    
    event = payload.get("event")
    logger.info(f"Razorpay webhook: {event}")
    
    try:
        if event == "payment.captured":
            result = await billing.handle_payment_captured(payload, clinic_id)
        elif event == "payment.failed":
            result = await billing.handle_payment_failed(payload, clinic_id)
        elif event == "refund.created":
            # Refund initiated
            result = {"success": True, "message": "Refund initiated"}
        elif event == "refund.processed":
            # Refund completed
            result = {"success": True, "message": "Refund processed"}
        elif event == "payment_link.paid":
            # Payment link paid
            result = await billing.handle_payment_captured(payload, clinic_id)
        elif event == "payment_link.expired":
            result = {"success": True, "message": "Payment link expired"}
        else:
            logger.info(f"Unhandled Razorpay event: {event}")
            result = {"success": True, "message": f"Event {event} acknowledged"}
        
        return result
        
    except Exception as e:
        logger.error(f"Webhook processing error: {e}")
        # Return 200 to prevent Razorpay retries
        return {"success": False, "message": f"Processing error: {str(e)}"}

# ==================== RECONCILIATION & REPORTS ====================

@router.post("/reconcile")
async def reconcile_payments(
    clinic_id: str = Depends(require_clinic_id)
):
    """Manually trigger payment reconciliation."""
    from app.services.billing import run_payment_reconciliation
    result = await run_payment_reconciliation(clinic_id)
    return result

@router.post("/reminders/send")
async def send_reminders(
    clinic_id: str = Depends(require_clinic_id)
):
    """Manually trigger payment reminders."""
    from app.services.billing import run_payment_reminders
    result = await run_payment_reminders(clinic_id)
    return result

@router.get("/reports/outstanding")
async def get_outstanding_report(
    days_overdue: int = Query(7, ge=1),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get outstanding invoices report."""
    from app.repo.invoices import get_outstanding_invoices
    invoices = await get_outstanding_invoices(clinic_id, days_overdue)
    
    total_amount = sum(inv["total"] for inv in invoices)
    
    return {
        "invoices": invoices,
        "total_outstanding": len(invoices),
        "total_amount": total_amount,
        "days_overdue": days_overdue
    }

@router.get("/reports/revenue")
async def get_revenue_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    doctor_id: Optional[int] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get revenue report for a date range."""
    from app.repo.invoices import fetch_all
    
    query = """
        SELECT 
            DATE(i.issued_at) as date,
            SUM(i.total) as daily_revenue,
            COUNT(i.id) as invoice_count
        FROM invoices i
        WHERE i.status = 'paid'
        AND i.issued_at::date BETWEEN :date_from AND :date_to
    """
    params = {"date_from": date_from, "date_to": date_to}
    
    if doctor_id:
        query += " AND i.doctor_id = :doctor_id"
        params["doctor_id"] = doctor_id
    
    query += " GROUP BY DATE(i.issued_at) ORDER BY date"
    
    rows = await fetch_all(query, params, clinic_id)
    
    total_revenue = sum(r["daily_revenue"] for r in rows)
    total_invoices = sum(r["invoice_count"] for r in rows)
    
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_revenue": total_revenue,
        "total_invoices": total_invoices,
        "daily_breakdown": rows
    }

@router.get("/reports/collection-efficiency")
async def get_collection_efficiency(
    date_from: date = Query(...),
    date_to: date = Query(...),
    clinic_id: str = Depends(require_clinic_id)
):
    """Get collection efficiency metrics."""
    from app.repo.invoices import fetch_all
    
    # Total invoiced
    invoiced = await fetch_one(
        """
        SELECT SUM(total) as total_invoiced, COUNT(*) as invoice_count
        FROM invoices
        WHERE issued_at::date BETWEEN :date_from AND :date_to
        AND status != 'draft'
        """,
        {"date_from": date_from, "date_to": date_to},
        clinic_id
    )
    
    # Total collected
    collected = await fetch_one(
        """
        SELECT SUM(total) as total_collected, COUNT(*) as paid_count
        FROM invoices
        WHERE paid_at::date BETWEEN :date_from AND :date_to
        AND status = 'paid'
        """,
        {"date_from": date_from, "date_to": date_to},
        clinic_id
    )
    
    # Overdue
    overdue = await fetch_one(
        """
        SELECT SUM(total) as overdue_amount, COUNT(*) as overdue_count
        FROM invoices
        WHERE status IN ('issued', 'overdue')
        AND issued_at::date <= :date_to
        """,
        {"date_to": date_to},
        clinic_id
    )
    
    total_invoiced = invoiced["total_invoiced"] or 0
    total_collected = collected["total_collected"] or 0
    total_overdue = overdue["overdue_amount"] or 0
    
    collection_rate = (total_collected / total_invoiced * 100) if total_invoiced > 0 else 0
    
    return {
        "period": {"from": date_from.isoformat(), "to": date_to.isoformat()},
        "total_invoiced": total_invoiced,
        "total_collected": total_collected,
        "total_overdue": total_overdue,
        "collection_rate": round(collection_rate, 2),
        "invoice_count": invoiced["invoice_count"] or 0,
        "paid_count": collected["paid_count"] or 0,
        "overdue_count": overdue["overdue_count"] or 0
    }

# ==================== PATIENT PAYMENT EXPERIENCE ====================

@router.get("/patient/{patient_phone}/invoices")
async def get_patient_invoices(
    patient_phone: str,
    status: Optional[str] = None,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get all invoices for a patient (for patient portal)."""
    from app.repo.patients import get_patient_by_phone
    from app.repo.invoices import list_invoices_for_patient
    
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    
    invoices = await list_invoices_for_patient(
        patient_id=patient.id,
        clinic_id=clinic_id,
        status=status
    )
    
    return {"invoices": invoices}

@router.get("/patient/{patient_phone}/payment-options")
async def get_payment_options(
    patient_phone: str,
    invoice_id: int,
    clinic_id: str = Depends(require_clinic_id)
):
    """Get available payment methods for an invoice."""
    from app.services.billing import BillingService
    
    invoice = await get_invoice(invoice_id, clinic_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    
    patient = await get_patient_by_phone(patient_phone, clinic_id)
    if not patient or invoice["patient_id"] != patient.id:
        raise HTTPException(403, "Not authorized")
    
    billing = BillingService()
    
    # Get payment link
    payment_link = await billing.create_payment_link(
        invoice_id=invoice_id,
        amount_paise=int(invoice["total"] * 100),
        patient_name=patient["name"],
        patient_phone=patient["phone"],
        patient_email=patient.get("email"),
        description=f"Payment for invoice {invoice['invoice_number']}",
        clinic_id=clinic_id
    )
    
    # Get UPI QR
    qr_data = await billing.create_upi_qr_code(
        amount_paise=int(invoice["total"] * 100),
        invoice_id=invoice_id,
        clinic_id=clinic_id
    )
    
    return {
        "invoice": {
            "id": invoice["id"],
            "number": invoice["invoice_number"],
            "total": invoice["total"],
            "status": invoice["status"]
        },
        "payment_link": payment_link["short_url"],
        "upi_qr": qr_data["qr_code_url"],
        "upi_string": qr_data["upi_string"],
        "methods": [
            {"id": "upi", "name": "UPI", "icon": "📱", "recommended": True},
            {"id": "card", "name": "Card", "icon": "💳"},
            {"id": "netbanking", "name": "Net Banking", "icon": "🏦"},
            {"id": "wallet", "name": "Wallet", "icon": "👛"}
        ]
    }