# Exotel Integration Setup & Testing Guide

## Overview

This guide walks you through setting up and testing the **Exotel Voice + WhatsApp unified number** integration for Clinic Autopilot.

## Architecture

```
┌─────────────────┐     ┌──────────────────┐     ┌────────────────────┐
│   Patient       │────▶│   Exotel         │────▶│  Clinic Core       │
│   (Call/WhatsApp)│     │   Virtual Number │     │  (FastAPI)         │
└─────────────────┘     └──────────────────┘     └────────────────────┘
                              │                        │
                              │  Webhooks              │
                              ▼                        ▼
                        ┌──────────────────┐     ┌────────────────────┐
                        │  Exotel Cloud    │     │  Sarvam TTS        │
                        │  (IVR, Recording)│     │  (Indian Voices)   │
                        └──────────────────┘     └────────────────────┘
```

## Prerequisites

1. **Exotel Account** with:
   - Virtual number (voice + WhatsApp)
   - API credentials (SID, API Key, API Token)
   - WhatsApp Business API enabled

2. **Sarvam AI Account** for TTS (Indian voices)

3. **Ngrok Account** for local testing (or deployed URL)

## Quick Start (Local Testing)

### 1. Start Infrastructure

```bash
cd /home/ihsaan/ihsaan/clinic-autopilot-core

# Start PostgreSQL and Redis
docker-compose -f docker-compose.yml -f docker-compose.override.yml up -d control-db redis

# Wait for health checks, then run migrations
docker-compose -f docker-compose.yml -f docker-compose.override.yml run --rm clinic-core python -c "
from app.core.database import init_db_manager
import asyncio
asyncio.run(init_db_manager())
"
```

### 2. Set Environment Variables

Create `.env` file:
```bash
# Exotel
EXOTEL_API_KEY=your_key
EXOTEL_API_TOKEN=your_token
EXOTEL_ACCOUNT_SID=your_sid
EXOTEL_BASE_URL=https://api.exotel.com/v1/Accounts

# Sarvam AI (TTS)
SARVAM_API_KEY=your_sarvam_key

# OpenAI (optional, for LLM intent)
OPENAI_API_KEY=your_openai_key

# Ngrok (for local testing)
NGROK_AUTHTOKEN=your_ngrok_token
```

### 3. Start Clinic Core

```bash
docker-compose -f docker-compose.yml -f docker-compose.override.yml up clinic-core
```

Server runs at `http://localhost:8000`

### 4. Start Ngrok Tunnel

```bash
# In another terminal
docker-compose -f docker-compose.yml -f docker-compose.override.yml --profile tunnel up ngrok
```

Get your public URL from:
- Ngrok web UI: `http://localhost:4040`
- Or logs: `docker logs clinic-autopilot-ngrok`

You'll get something like: `https://abc123.ngrok.io`

### 5. Configure Exotel Webhooks

In **Exotel Dashboard** → **Your Virtual Number** → **Settings**:

| Webhook Type | URL |
|-------------|-----|
| **Voice URL** | `https://abc123.ngrok.io/api/exotel/voice/test-clinic/webhook` |
| **Voice Method** | POST |
| **Status Callback** | `https://abc123.ngrok.io/api/exotel/status/test-clinic` |
| **WhatsApp Webhook** | `https://abc123.ngrok.io/api/exotel/whatsapp/test-clinic/webhook` |

**Voice Applet** (for IVR):
- Create an Applet → **IVR Menu**
- Action: **HTTP** → Your Voice URL
- Method: **POST**
- Assign to your virtual number

## Testing the Integration

### Run Automated Tests

```bash
cd /home/ihsaan/ihsaan/clinic-autopilot-core
python test_exotel.py
```

Expected output:
```
============================================================
EXOTEL INTEGRATION TESTS
============================================================

=== Testing Webhook URLs Endpoint ===
✓ Webhook URLs endpoint works!

=== Testing Exotel Voice Webhook - Incoming Call ===
✓ Incoming call webhook works!

=== Testing Exotel Voice Webhook - DTMF Input ===
✓ DTMF input webhook works!

=== Testing Exotel Voice Webhook - Speech Input ===
✓ Speech input webhook works!

=== Testing Exotel WhatsApp Webhook ===
✓ WhatsApp webhook works!

=== Testing Outbound Call Endpoint ===
✓ Outbound call endpoint works!

=== Testing Exotel WhatsApp Send Endpoint ===
✓ Exotel WhatsApp send endpoint works!

============================================================
ALL TESTS PASSED! ✓
============================================================
```

### Manual Testing with Exotel

#### Test 1: Incoming Voice Call
1. Call your Exotel virtual number
2. You should hear: "Hello! Welcome to [Clinic Name]. Press 1 to book..."
3. Press `1` → Should respond with booking flow
4. Press `2` → Should list your appointments
5. Press `3` → Should escalate to staff
6. Speak naturally: "I want to book with Dr. Sharma tomorrow 10am"

#### Test 2: WhatsApp Message
1. Send WhatsApp message to your Exotel number: "Hi, book appointment"
2. Should receive AI response with available slots
3. Continue booking flow naturally

#### Test 3: Outbound Call (via API)
```bash
curl -X POST https://abc123.ngrok.io/api/exotel/outbound-call \
  -H "Content-Type: application/json" \
  -d '{
    "to_number": "919876543210",
    "message": "Hello! Your appointment with Dr. Sharma is confirmed for tomorrow at 10 AM."
  }'
```

#### Test 4: Outbound WhatsApp (via API)
```bash
curl -X POST https://abc123.ngrok.io/api/exotel/whatsapp/send \
  -H "Content-Type: application/json" \
  -d '{
    "to_number": "919876543210",
    "message": "Your appointment is confirmed for tomorrow at 10 AM with Dr. Sharma."
  }'
```

## ExoML Reference

The system generates ExoML (Exotel Markup Language) for voice interactions:

### Greeting with Gather
```xml
<Response>
    <Say language="en-IN" voice="woman">
        Hello! Welcome to City Dental Studio. 
        Press 1 to book an appointment. 
        Press 2 to check your appointments. 
        Press 3 to speak to our staff.
    </Say>
    <Gather action="/api/exotel/voice/test-clinic/process" method="POST" 
            numDigits="1" timeout="10" speechTimeout="auto" input="dtmf speech">
        <Say language="en-IN" voice="woman">Please make your selection or speak after the beep.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">We didn't receive any input. Please call back later.</Say>
</Response>
```

### Response with TTS + Gather
```xml
<Response>
    <Say language="en-IN" voice="woman">
        Your appointment with Dr. Sharma is confirmed for tomorrow at 10:00 AM.
    </Say>
    <Gather action="/api/exotel/voice/test-clinic/process" method="POST" 
            numDigits="1" timeout="10" speechTimeout="auto" input="dtmf speech">
        <Say language="en-IN" voice="woman">Press 1 to book, 2 for appointments, 3 for staff, or speak your request.</Say>
    </Gather>
    <Say language="en-IN" voice="woman">Thank you for calling City Dental Studio. Goodbye!</Say>
</Response>
```

## Production Deployment

### 1. Use Real Domain (Not Ngrok)
- Configure custom domain with SSL
- Update Exotel webhooks to use production URL

### 2. Configure Exotel in Provisioning
The provisioning worker automatically configures Exotel webhooks when a new clinic is created.

### 3. Monitor Logs
```bash
# View clinic core logs
docker logs -f clinic-autopilot-core-prod

# View Exotel webhook calls
# Check Exotel dashboard → Logs
```

### 4. Sarvam TTS Configuration
Supported Indian voices:
- `kavya` (Female, Hindi/English)
- `anushka` (Female, Hindi/English)
- `manisha` (Female, Hindi/English)
- `abhilash` (Male, Hindi/English)

Set in clinic settings or env: `SARVAM_SPEAKER=kavya`

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Webhook not receiving calls | Check Exotel webhook URL, ensure ngrok/domain is accessible |
| TTS not playing | Verify Sarvam API key, check audio format (WAV) |
| Speech not recognized | Ensure `input="dtmf speech"` in Gather, check language |
| WhatsApp not working | Verify Exotel WhatsApp Business API is approved |
| Call drops | Check ExoML validity, ensure proper Response closure |

## API Endpoints Summary

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/exotel/voice/{clinic_id}/webhook` | POST | Main voice webhook (incoming, dtmf, speech) |
| `/api/exotel/voice/{clinic_id}/process` | POST | Voice process (DTMF/speech after Gather) |
| `/api/exotel/whatsapp/{clinic_id}/webhook` | POST | WhatsApp Business API webhook |
| `/api/exotel/status/{clinic_id}` | POST | Call status callbacks |
| `/api/exotel/outbound-call` | POST | Make outbound call |
| `/api/exotel/whatsapp/send` | POST | Send WhatsApp message |
| `/api/exotel/webhook-urls` | GET | Get webhook URLs for config |
| `/api/exotel/configure` | POST | Configure Exotel number |

## Next Steps

1. ✅ **Voice + WhatsApp unified number** - DONE
2. 🔄 **Core booking engine + waitlist** - Next
3. 🔄 **Post-visit follow-up + Google Reviews** 
4. 🔄 **Doctor dashboard + morning briefing**
5. 🔄 **Multi-language support (Hindi/Tamil/Telugu)**
6. 🔄 **Billing + payment collection via WhatsApp**

---

**Ready for the next feature? Tell me what to work on!**