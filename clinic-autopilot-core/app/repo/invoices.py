"""Invoices repository - manages GST-compliant invoices and billing."""
from typing import List, Optional, Dict, Any
from datetime import date, datetime
from decimal import Decimal
from app.repo.base import fetch_one, fetch_all, execute, execute_insert, require_clinic_id

async def create_invoice(
    appointment_id: int,
    patient_id: int,
    doctor_id: int,
    items: List[Dict[str, Any]],
    clinic_id: str = None
) -> Dict[str, Any]:
    """Create a new GST-compliant invoice."""
    # Calculate totals
    subtotal = sum(Decimal(str(item.get("amount", 0))) for item in items)
    gst_rate = Decimal("0.18")  # 18% GST for healthcare
    gst_amount = subtotal * gst_rate
    total = subtotal + gst_amount
    
    # Generate invoice number
    invoice_number = await generate_invoice_number(clinic_id)
    
    invoice_id = await execute_insert(
        """
        INSERT INTO invoices 
            (invoice_number, appointment_id, patient_id, doctor_id, items, subtotal, gst_rate, gst_amount, total, status, created_at)
        VALUES (:invoice_number, :appointment_id, :patient_id, :doctor_id, :items, :subtotal, :gst_rate, :gst_amount, :total, 'draft', NOW())
        RETURNING id
        """,
        {
            "invoice_number": invoice_number,
            "appointment_id": appointment_id,
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "items": items,
            "subtotal": float(subtotal),
            "gst_rate": float(gst_rate),
            "gst_amount": float(gst_amount),
            "total": float(total)
        },
        clinic_id
    )
    
    return await get_invoice(invoice_id, clinic_id)

async def generate_invoice_number(clinic_id: str) -> str:
    """Generate unique invoice number with format: INV-YYYYMMDD-XXXX"""
    from app.repo.base import fetch_one
    today = datetime.now().strftime("%Y%m%d")
    prefix = f"INV-{today}-"
    
    row = await fetch_one(
        "SELECT COUNT(*) as count FROM invoices WHERE invoice_number LIKE :prefix",
        {"prefix": f"{prefix}%"},
        clinic_id
    )
    count = row["count"] if row else 0
    return f"{prefix}{count + 1:04d}"

async def get_invoice(invoice_id: int, clinic_id: str = None) -> Optional[Dict[str, Any]]:
    """Get invoice by ID."""
    row = await fetch_one(
        "SELECT * FROM invoices WHERE id = :id",
        {"id": invoice_id},
        clinic_id
    )
    return row

async def list_invoices_for_patient(
    patient_id: int,
    clinic_id: str = None,
    status: Optional[str] = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """List invoices for a patient."""
    query = """
        SELECT i.*, a.starts_at as appointment_date, d.name as doctor_name
        FROM invoices i
        LEFT JOIN appointments a ON i.appointment_id = a.id
        LEFT JOIN doctors d ON i.doctor_id = d.id
        WHERE i.patient_id = :patient_id
    """
    params = {"patient_id": patient_id}
    
    if status:
        query += " AND i.status = :status"
        params["status"] = status
    
    query += " ORDER BY i.created_at DESC LIMIT :limit"
    params["limit"] = limit
    
    rows = await fetch_all(query, params, clinic_id)
    return rows

async def finalize_invoice(invoice_id: int, clinic_id: str = None) -> bool:
    """Mark invoice as issued and generate PDF."""
    result = await execute(
        "UPDATE invoices SET status = 'issued', issued_at = NOW() WHERE id = :id AND status = 'draft'",
        {"id": invoice_id},
        clinic_id
    )
    return result > 0

async def mark_invoice_paid(invoice_id: int, payment_id: int, clinic_id: str = None) -> bool:
    """Mark invoice as paid."""
    result = await execute(
        "UPDATE invoices SET status = 'paid', paid_at = NOW(), payment_id = :payment_id WHERE id = :id",
        {"id": invoice_id, "payment_id": payment_id},
        clinic_id
    )
    return result > 0

async def get_outstanding_invoices(
    clinic_id: str = None,
    days_overdue: int = 7
) -> List[Dict[str, Any]]:
    """Get overdue invoices for follow-up."""
    cutoff = (datetime.now() - timedelta(days=days_overdue)).date()
    rows = await fetch_all(
        """
        SELECT i.*, p.name as patient_name, p.phone as patient_phone, 
               d.name as doctor_name, a.starts_at as appointment_date
        FROM invoices i
        JOIN patients p ON i.patient_id = p.id
        LEFT JOIN doctors d ON i.doctor_id = d.id
        LEFT JOIN appointments a ON i.appointment_id = a.id
        WHERE i.status IN ('issued', 'overdue')
        AND i.issued_at::date <= :cutoff
        ORDER BY i.issued_at ASC
        """,
        {"cutoff": cutoff},
        clinic_id
    )
    return rows

async def create_payment_link(invoice_id: int, amount: float, clinic_id: str) -> Dict[str, Any]:
    """Create Razorpay payment link for an invoice."""
    # In production, would call Razorpay API
    # For now, return mock response
    return {
        "payment_link_id": f"plink_{invoice_id}_{int(datetime.now().timestamp())}",
        "short_url": f"https://rzp.io/i/mock_{invoice_id}",
        "amount": amount,
        "currency": "INR",
        "expire_at": int((datetime.now() + timedelta(days=7)).timestamp())
    }