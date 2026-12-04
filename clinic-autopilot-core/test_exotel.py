"""
Test script for Exotel webhook integration.
Run this to test the Exotel voice and WhatsApp webhook endpoints locally.
"""
import asyncio
import json
from datetime import datetime
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

# Test clinic ID (must exist in database)
TEST_CLINIC_ID = "test-clinic"

# Headers for clinic context
CLINIC_HEADERS = {"X-Clinic-ID": TEST_CLINIC_ID}

def test_voice_webhook_incoming():
    """Test incoming call webhook."""
    print("\n=== Testing Exotel Voice Webhook - Incoming Call ===")
    
    form_data = {
        "EventType": "incoming_call",
        "From": "919876543210",
        "To": "918000000000",
        "CallSid": "test_call_123",
        "Direction": "incoming",
    }
    
    response = client.post(
        f"/api/exotel/voice/{TEST_CLINIC_ID}/webhook",
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.text[:500]}")
    assert response.status_code == 200
    assert "exoml" in response.text.lower() or "<Response>" in response.text
    print("✓ Incoming call webhook works!")

def test_voice_webhook_dtmf():
    """Test DTMF input webhook."""
    print("\n=== Testing Exotel Voice Webhook - DTMF Input ===")
    
    form_data = {
        "EventType": "dtmf",
        "From": "919876543210",
        "To": "918000000000",
        "CallSid": "test_call_123",
        "Digits": "1",
    }
    
    response = client.post(
        f"/api/exotel/voice/{TEST_CLINIC_ID}/process",
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.text[:500]}")
    assert response.status_code == 200
    print("✓ DTMF input webhook works!")

def test_voice_webhook_speech():
    """Test speech input webhook."""
    print("\n=== Testing Exotel Voice Webhook - Speech Input ===")
    
    form_data = {
        "EventType": "speech",
        "From": "919876543210",
        "To": "918000000000",
        "CallSid": "test_call_123",
        "SpeechResult": "I want to book an appointment with Dr. Sharma tomorrow at 10am",
    }
    
    response = client.post(
        f"/api/exotel/voice/{TEST_CLINIC_ID}/process",
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.text[:500]}")
    assert response.status_code == 200
    print("✓ Speech input webhook works!")

def test_whatsapp_webhook():
    """Test Exotel WhatsApp webhook."""
    print("\n=== Testing Exotel WhatsApp Webhook ===")
    
    payload = {
        "type": "message",
        "message": {
            "from": "919876543210",
            "to": "918000000000",
            "text": {"body": "Hello, I want to book an appointment"},
            "timestamp": str(int(datetime.now().timestamp()))
        }
    }
    
    response = client.post(
        f"/api/exotel/whatsapp/{TEST_CLINIC_ID}/webhook",
        json=payload,
        headers={"Content-Type": "application/json", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 200
    print("✓ WhatsApp webhook works!")

def test_webhook_urls():
    """Test webhook URLs endpoint."""
    print("\n=== Testing Webhook URLs Endpoint ===")
    
    response = client.get(f"/api/exotel/webhook-urls", headers=CLINIC_HEADERS)
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 200
    print("✓ Webhook URLs endpoint works!")

def test_outbound_call():
    """Test outbound call endpoint."""
    print("\n=== Testing Outbound Call Endpoint ===")
    
    payload = {
        "to_number": "919876543210",
        "message": "Hello! This is a test call from Clinic Autopilot. Your appointment is confirmed for tomorrow at 10 AM."
    }
    
    response = client.post(
        f"/api/exotel/outbound-call",
        json=payload,
        headers={"Content-Type": "application/json", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 200
    print("✓ Outbound call endpoint works!")

def test_exotel_whatsapp_send():
    """Test Exotel WhatsApp send endpoint."""
    print("\n=== Testing Exotel WhatsApp Send Endpoint ===")
    
    payload = {
        "to_number": "919876543210",
        "message": "Your appointment is confirmed for tomorrow at 10 AM with Dr. Sharma."
    }
    
    response = client.post(
        f"/api/exotel/whatsapp/send",
        json=payload,
        headers={"Content-Type": "application/json", **CLINIC_HEADERS}
    )
    
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 200
    print("✓ Exotel WhatsApp send endpoint works!")

def run_all_tests():
    """Run all tests."""
    print("=" * 60)
    print("EXOTEL INTEGRATION TESTS")
    print("=" * 60)
    
    try:
        test_webhook_urls()
        test_voice_webhook_incoming()
        test_voice_webhook_dtmf()
        test_voice_webhook_speech()
        test_whatsapp_webhook()
        test_outbound_call()
        test_exotel_whatsapp_send()
        
        print("\n" + "=" * 60)
        print("ALL TESTS PASSED! ✓")
        print("=" * 60)
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    run_all_tests()