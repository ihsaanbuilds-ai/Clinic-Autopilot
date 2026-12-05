"""
Billing Service - Razorpay integration for UPI/QR payments in WhatsApp.

Handles:
- Payment link creation
- UPI/QR code generation
- Webhook handling for payment status
- Refund processing
- Invoice payment reconciliation
"""
import os
import hmac
import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from decimal import Decimal

import httpx
import razorpay

from app.repo.invoices import (
    create_invoice, get_invoice, finalize_invoice, mark_invoice_paid,
    get_outstanding_invoices, create_payment_link
)
from app.repo.payments import create_payment, update_payment_status
from app.repo.appointments import get_appointment
from app.repo.patients import get_patient_by_id
from app.core.middleware import get_current_clinic
from app.channels.whatsapp import send_whatsapp_message

logger = logging.getLogger(__name__)

# Razorpay configuration
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET")

# Initialize Razorpay client
razorpay_client = None
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# Payment method constants
PAYMENT_METHODS = {
    "upi": {"name": "UPI", "qr_code": True},
    "card": {"name": "Card", "qr_code": False},
    "netbanking": {"name": "Net Banking", "qr_code": False},
    "wallet": {"name": "Wallet", "qr_code": False},
    "emi": {"name": "EMI", "qr_code": False}
}

class BillingService:
    """Main billing service for payment processing."""
    
    def __init__(self):
        self.client = razorpay_client
    
    def is_configured(self) -> bool:
        """Check if Razorpay is configured."""
        return self.client is not None
    
    async def create_payment_link(
        self,
        invoice_id: int,
        amount_paise: int,
        patient_name: str,
        patient_phone: str,
        patient_email: str = None,
        description: str = "Clinic appointment payment",
        clinic_id: str = None
    ) -> Dict[str, Any]:
        """Create a Razorpay payment link for an invoice."""
        if not self.is_configured():
            # Return mock for development
            return await create_payment_link(invoice_id, amount_paise / 100, clinic_id)
        
        try:
            payload = {
                "amount": amount_paise,
                "currency": "INR",
                "description": description,
                "customer": {
                    "name": patient_name,
                    "contact": patient_phone,
                    "email": patient_email
                },
                "notify": {
                    "sms": True,
                    "email": bool(patient_email)
                },
                "reminder_enable": True,
                "notes": {
                    "invoice_id": str(invoice_id),
                    "clinic_id": clinic_id or ""
                },
                "expire_by": int((datetime.now() + timedelta(days=7)).timestamp())
            }
            
            link = self.client.payment_link.create(payload)
            
            # Store payment link ID in invoice
            from app.repo.invoices import execute
            await execute(
                "UPDATE invoices SET payment_link_id = :link_id WHERE id = :id",
                {"id": invoice_id, "link_id": link["id"]},
                clinic_id
            )
            
            return {
                "payment_link_id": link["id"],
                "short_url": link["short_url"],
                "amount": link["amount"],
                "currency": link["currency"],
                "expire_at": link["expire_by"]
            }
            
        except Exception as e:
            logger.error(f"Failed to create payment link: {e}")
            # Fallback to mock
            return await create_payment_link(invoice_id, amount_paise / 100, clinic_id)
    
    async def create_upi_qr_code(
        self,
        amount_paise: int,
        invoice_id: int,
        clinic_id: str
    ) -> Dict[str, Any]:
        """Generate UPI QR code for payment."""
        # In production, would use Razorpay's UPI QR API
        # For now, return mock QR data
        upi_string = f"upi://pay?pa=clinic@upi&pn=Clinic&am={amount_paise/100}&cu=INR&tn=Invoice%20{invoice_id}"
        
        return {
            "upi_string": upi_string,
            "qr_code_url": f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={upi_string}",
            "amount": amount_paise / 100,
            "invoice_id": invoice_id
        }
    
    async def verify_webhook_signature(self, payload: bytes, signature: str) -> bool:
        """Verify Razorpay webhook signature."""
        if not RAZORPAY_WEBHOOK_SECRET:
            return True  # Skip verification in development
        
        expected_signature = hmac.new(
            RAZORPAY_WEBHOOK_SECRET.encode(),
            payload,
            hashlib.sha256
        ).hexdigest()
        
        return hmac.compare_digest(expected_signature, signature)
    
    async def handle_payment_captured(self, payload: Dict[str, Any], clinic_id: str) -> Dict[str, Any]:
        """Handle payment.captured webhook event."""
        payment_entity = payload.get("payment", {}).get("entity", {})
        payment_link_entity = payload.get("payment_link", {}).get("entity", {})
        
        payment_id = payment_entity.get("id")
        payment_link_id = payment_link_entity.get("id")
        amount = payment_entity.get("amount", 0) / 100  # Convert from paise
        status = payment_entity.get("status")
        
        # Get invoice ID from notes
        notes = payment_entity.get("notes", {})
        invoice_id = int(notes.get("invoice_id", 0)) if notes.get("invoice_id") else None
        
        if not invoice_id and payment_link_id:
            # Try to find invoice by payment link ID
            from app.repo.invoices import fetch_one
            invoice = await fetch_one(
                "SELECT id FROM invoices WHERE payment_link_id = :link_id",
                {"link_id": payment_link_id},
                clinic_id
            )
            invoice_id = invoice["id"] if invoice else None
        
        if not invoice_id:
            logger.warning(f"Could not find invoice for payment {payment_id}")
            return {"success": False, "message": "Invoice not found"}
        
        # Create payment record
        from app.repo.appointments import get_appointment
        from app.repo.invoices import get_invoice
        
        invoice = await get_invoice(invoice_id, clinic_id)
        if not invoice:
            return {"success": False, "message": "Invoice not found"}
        
        appointment = await get_appointment(invoice["appointment_id"], clinic_id) if invoice.get("appointment_id") else None
        
        # Create payment record
        from app.repo.payments import create_payment
        payment = await create_payment(
            appointment_id=invoice.get("appointment_id", 0),
            patient_id=invoice["patient_id"],
            doctor_id=invoice["doctor_id"],
            amount_paise=int(amount * 100),
            method="upi" if payment_entity.get("method") == "upi" else "online",
            status="completed",
            transaction_id=payment_id,
            clinic_id=clinic_id
        )
        
        # Mark invoice as paid
        await mark_invoice_paid(invoice_id, payment["id"], clinic_id)
        
        # Send confirmation to patient
        patient = await get_patient_by_id(invoice["patient_id"], clinic_id)
        if patient:
            await send_whatsapp_message(
                patient["phone"],
                f"✅ Payment of ₹{amount:.2f} received for invoice {invoice['invoice_number']}. Thank you!",
                clinic_id=clinic_id
            )
        
        # Notify doctor
        doctor = await get_doctor_by_id(invoice["doctor_id"], clinic_id)
        if doctor and doctor.get("phone"):
            await send_whatsapp_message(
                doctor["phone"],
                f"💰 Payment received: ₹{amount:.2f} from {patient['name']} for invoice {invoice['invoice_number']}",
                clinic_id=clinic_id
            )
        
        return {"success": True, "payment_id": payment["id"], "invoice_id": invoice_id}
    
    async def handle_payment_failed(self, payload: Dict[str, Any], clinic_id: str) -> Dict[str, Any]:
        """Handle payment.failed webhook event."""
        payment_entity = payload.get("payment", {}).get("entity", {})
        payment_id = payment_entity.get("id")
        error_code = payment_entity.get("error_code")
        error_description = payment_entity.get("error_description")
        
        notes = payment_entity.get("notes", {})
        invoice_id = int(notes.get("invoice_id", 0)) if notes.get("invoice_id") else None
        
        # Update payment record
        from app.repo.payments import update_payment_status
        await update_payment_status(
            payment_id=payment_id,  # This would need the internal payment ID
            status="failed",
            clinic_id=clinic_id
        )
        
        # Notify patient
        if invoice_id:
            invoice = await get_invoice(invoice_id, clinic_id)
            patient = await get_patient_by_id(invoice["patient_id"], clinic_id)
            if patient:
                await send_whatsapp_message(
                    patient["phone"],
                    f"❌ Payment failed for invoice {invoice['invoice_number']}: {error_description}. Please try again.",
                    clinic_id=clinic_id
                )
        
        return {"success": True, "message": "Failure handled"}

    async def process_refund(
        self,
        payment_id: str,
        amount: Optional[float] = None,
        reason: str = "Patient request",
        clinic_id: str = None
    ) -> Dict[str, Any]:
        """Process a refund for a payment."""
        if not self.is_configured():
            return {"success": False, "message": "Razorpay not configured"}
        
        try:
            payload = {
                "payment_id": payment_id,
                "reason": reason
            }
            if amount:
                payload["amount"] = int(amount * 100)  # Convert to paise
            
            refund = self.client.refund.create(payment_id, payload)
            
            # Update payment record
            from app.repo.payments import update_payment_status
            await update_payment_status(
                payment_id=payment_id,
                status="refunded",
                clinic_id=clinic_id
            )
            
            return {
                "success": True,
                "refund_id": refund["id"],
                "amount": refund["amount"] / 100,
                "status": refund["status"]
            }
        except Exception as e:
            logger.error(f"Refund failed: {e}")
            return {"success": False, "message": str(e)}
    
    async def send_payment_reminder(
        self,
        invoice_id: int,
        clinic_id: str
    ) -> Dict[str, Any]:
        """Send payment reminder via WhatsApp with payment link."""
        invoice = await get_invoice(invoice_id, clinic_id)
        if not invoice or invoice["status"] not in ("issued", "overdue"):
            return {"success": False, "message": "Invoice not eligible for reminder"}
        
        patient = await get_patient_by_id(invoice["patient_id"], clinic_id)
        if not patient:
            return {"success": False, "message": "Patient not found"}
        
        # Create/get payment link
        payment_link = await self.create_payment_link(
            invoice_id=invoice_id,
            amount_paise=int(invoice["total"] * 100),
            patient_name=patient["name"],
            patient_phone=patient["phone"],
            patient_email=patient.get("email"),
            description=f"Payment for invoice {invoice['invoice_number']}",
            clinic_id=clinic_id
        )
        
        message = (
            f"🔔 Payment Reminder\n\n"
            f"Hi {patient['name']},\n\n"
            f"Your payment of ₹{invoice['total']:.2f} for invoice {invoice['invoice_number']} is due.\n\n"
            f"💳 Pay now: {payment_link['short_url']}\n\n"
            f"Or scan QR code in the payment page.\n\n"
            f"Thank you!"
        )
        
        success = await send_whatsapp_message(patient["phone"], message, clinic_id=clinic_id)
        
        if success:
            # Log reminder sent
            from app.repo.invoices import execute
            await execute(
                "UPDATE invoices SET last_reminder_at = NOW(), reminder_count = reminder_count + 1 WHERE id = :id",
                {"id": invoice_id},
                clinic_id
            )
        
        return {"success": success, "message": "Reminder sent" if success else "Failed to send"}

    async def auto_reconcile_payments(self, clinic_id: str) -> Dict[str, Any]:
        """Automatically reconcile payments with invoices."""
        # Get all issued/overdue invoices
        outstanding = await get_outstanding_invoices(clinic_id)
        
        reconciled = 0
        errors = 0
        
        for invoice in outstanding:
            if invoice.get("payment_link_id"):
                # Check payment status via Razorpay
                if self.is_configured():
                    try:
                        link = self.client.payment_link.fetch(invoice["payment_link_id"])
                        if link["status"] == "paid":
                            await mark_invoice_paid(invoice["id"], invoice.get("payment_id"), clinic_id)
                            reconciled += 1
                    except Exception as e:
                        logger.error(f"Reconciliation failed for invoice {invoice['id']}: {e}")
                        errors += 1
        
        return {
            "reconciled": reconciled,
            "errors": errors,
            "total_outstanding": len(outstanding)
        }


# Global billing service instance
billing_service = BillingService()


# ==================== CONVENIENCE FUNCTIONS ====================

async def create_invoice_for_appointment(
    appointment_id: int,
    items: List[Dict[str, Any]],
    clinic_id: str
) -> Dict[str, Any]:
    """Create and finalize invoice for an appointment."""
    appointment = await get_appointment(appointment_id, clinic_id)
    if not appointment:
        raise ValueError("Appointment not found")
    
    invoice = await create_invoice(
        appointment_id=appointment_id,
        patient_id=appointment["patient_id"],
        doctor_id=appointment["doctor_id"],
        items=items,
        clinic_id=clinic_id
    )
    
    # Finalize invoice
    await finalize_invoice(invoice["id"], clinic_id)
    
    return invoice


async def send_invoice_with_payment_link(
    invoice_id: int,
    clinic_id: str
) -> Dict[str, Any]:
    """Send invoice with payment link via WhatsApp."""
    invoice = await get_invoice(invoice_id, clinic_id)
    if not invoice:
        return {"success": False, "message": "Invoice not found"}
    
    patient = await get_patient_by_id(invoice["patient_id"], clinic_id)
    if not patient:
        return {"success": False, "message": "Patient not found"}
    
    billing = BillingService()
    
    # Create payment link
    payment_link = await billing.create_payment_link(
        invoice_id=invoice_id,
        amount_paise=int(invoice["total"] * 100),
        patient_name=patient["name"],
        patient_phone=patient["phone"],
        patient_email=patient.get("email"),
        description=f"Payment for invoice {invoice['invoice_number']}",
        clinic_id=clinic_id
    )
    
    # Generate UPI QR
    qr_data = await billing.create_upi_qr_code(
        amount_paise=int(invoice["total"] * 100),
        invoice_id=invoice_id,
        clinic_id=clinic_id
    )
    
    # Send WhatsApp message with payment link and QR
    message = (
        f"🧾 Invoice {invoice['invoice_number']}\n\n"
        f"Hi {patient['name']},\n\n"
        f"Your invoice for ₹{invoice['total']:.2f} is ready.\n\n"
        f"💳 Pay now: {payment_link['short_url']}\n\n"
        f"📱 Or scan QR code to pay via UPI\n\n"
        f"Due: 7 days from invoice date\n\n"
        f"Thank you!"
    )
    
    success = await send_whatsapp_message(patient["phone"], message, clinic_id=clinic_id)
    
    # Also send QR code image (would need media upload in production)
    if qr_data.get("qr_code_url"):
        qr_message = f"📱 Scan this QR to pay via UPI:\n{qr_data['qr_code_url']}"
        await send_whatsapp_message(patient["phone"], qr_message, clinic_id=clinic_id)
    
    return {"success": success, "payment_link": payment_link, "qr_data": qr_data}


# ==================== SCHEDULED JOBS ====================

async def run_payment_reminders(clinic_id: str):
    """Send payment reminders for overdue invoices."""
    billing = BillingService()
    outstanding = await get_outstanding_invoices(clinic_id, days_overdue=7)
    
    sent = 0
    for invoice in outstanding:
        result = await billing.send_payment_reminder(invoice["id"], clinic_id)
        if result["success"]:
            sent += 1
    
    logger.info(f"Sent {sent} payment reminders for clinic {clinic_id}")
    return {"sent": sent, "total": len(outstanding)}


async def run_payment_reconciliation(clinic_id: str):
    """Reconcile payments with invoices."""
    billing = BillingService()
    result = await billing.auto_reconcile_payments(clinic_id)
    logger.info(f"Payment reconciliation for clinic {clinic_id}: {result}")
    return result