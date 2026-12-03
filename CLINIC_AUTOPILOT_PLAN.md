# Clinic Autopilot - Multi-Clinic SaaS Implementation Plan

## Architecture Decisions (Confirmed)

| Decision | Choice |
|----------|--------|
| **Base Codebase** | clinic-autopilot (Python/FastAPI) |
| **WhatsApp** | Baileys (unofficial) - one number per clinic |
| **Voice** | Exotel - separate number per clinic |
| **TTS** | Sarvam AI (Indian voices) |
| **Database** | Separate PostgreSQL database per clinic |
| **Billing** | Per-clinic monthly subscription (fixed tiers) |
| **Control Plane** | Next.js SaaS boilerplate (clinic owner portal) + FastAPI Admin API |
| **Provisioning** | Fully automated: signup → DB → Exotel number → Baileys session → credentials |
| **Deployment** | Multi-clinic SaaS on cloud (Render/Railway/Fly.io) |

---

## Phase 1: SaaS Control Plane (Weeks 1-2)

### 1.1 Next.js Clinic Owner Portal (SaaS Boilerplate)
- **Repo**: `/home/ihsaan/ihsaan/clinic-autopilot-saas/`
- **Stack**: Next.js 14 + TypeScript + Tailwind + Prisma + NextAuth
- **Features**:
  - Landing page + pricing tiers
  - Clinic signup (email, clinic name, phone, doctor details)
  - Clinic owner dashboard (usage, subscription, settings)
  - WhatsApp QR code display (Baileys pairing)
  - Exotel number display + call logs
  - Subscription management (Razorpay/Stripe)
  - Team management (receptionists, doctors)

### 1.2 FastAPI Admin API (Internal)
- **Endpoints**:
  - `POST /admin/clinics` - Provision new clinic
  - `GET /admin/clinics` - List all clinics
  - `POST /admin/clinics/{id}/provision` - Trigger provisioning
  - `POST /admin/clinics/{id}/whatsapp/connect` - Generate Baileys QR
  - `POST /admin/clinics/{id}/voice/provision` - Provision Exotel number
  - `GET /admin/clinics/{id}/status` - Health check
  - `POST /admin/billing/webhook` - Razorpay/Stripe webhooks

### 1.3 Provisioning Engine (Automated)
```
Clinic Signup
     ↓
Create isolated PostgreSQL database (clinic_{slug})
     ↓
Run migrations (schema.sql)
     ↓
Seed: clinic config, doctors, working hours, fees
     ↓
Provision Exotel number via API
     ↓
Start Baileys session (Docker container per clinic)
     ↓
Generate pairing QR code
     ↓
Store credentials in control plane DB
     ↓
Send welcome email + dashboard access to clinic owner
```

---

## Phase 2: Multi-Tenant Core Refactor (Weeks 2-3)

### 2.1 Database Architecture
```
Control Plane DB (PostgreSQL)
├── clinics (id, slug, name, owner_email, status, tier, created_at)
├── subscriptions (clinic_id, plan, status, current_period_end)
├── exotel_numbers (clinic_id, number, sid, status)
├── baileys_sessions (clinic_id, session_id, status, qr_code)
└── audit_logs

Per-Clinic DB (PostgreSQL each)
├── doctors, doctor_hours, doctor_leaves
├── patients, appointments, waitlist_entries
├── conversations, escalations, reviews, settings
├── post_consultations, slot_holds, blocked_dates
└── license (single row per clinic)
```

### 2.2 Connection Pool Manager
- `ClinicDBManager` class: manages pool per clinic
- Lazy connection: create pool on first request
- Pool recycling: close idle pools after 10 min
- Health checks per clinic

### 2.3 Request Context
- Middleware extracts `clinic_id` from:
  - Subdomain: `clinic1.autopilot.ai` → clinic_id
  - Header: `X-Clinic-ID` (for webhooks)
  - JWT token (for API)
- All repository functions accept `clinic_id` / use context

---

## Phase 3: WhatsApp + Voice Integration (Weeks 3-4)

### 3.1 Baileys Multi-Session Manager
```
BaileysManager
├── sessions: Map<clinic_id, BaileysSession>
├── startSession(clinic_id) → QR code
├── stopSession(clinic_id)
├── restartSession(clinic_id)
├── onMessage(clinic_id, message) → route to clinic's receptionist
└── healthCheck() → restart dead sessions
```
- Each clinic = separate Baileys process (Docker container) for isolation
- Session persistence: `./data/baileys/{clinic_id}/`
- Auto-reconnect with exponential backoff
- QR code served via Admin API for dashboard display

### 3.2 Exotel Integration (Per Clinic)
- Exotel API: provision number, configure webhook, get call logs
- Webhook: `/api/voice/{clinic_id}/process-call` (per-clinic routing)
- Sarvam TTS: reuse existing `sarvam_service.py`
- Call recording + transcription (optional)

### 3.3 Unified Message Router
```
Incoming Message (WhatsApp/Voice)
     ↓
Identify clinic_id (from_number mapping)
     ↓
Load clinic config (doctors, hours, fees, timezone)
     ↓
Route to ReceptionistEngine(clinic_id)
     ↓
Process intent → reply
     ↓
Send via appropriate channel (Baileys/Exotel)
```

---

## Phase 4: Core Features (Weeks 4-6)

### 4.1 Appointment Booking (Multi-Doctor)
- Slot search across doctors
- Doctor-specific hours/leaves
- Slot holds (10 min) during booking flow
- Conflict prevention (unique index per clinic DB)

### 4.2 Waitlist + Auto-Backfill
- Priority queue per (doctor, date, time)
- Auto-offer on cancellation (2-hour minimum before slot)
- Claim/expiry flow (30 min TTL)
- Cascade to next patient

### 4.3 Reminders
- 24h advance: "Confirm (1) / Cancel (2)"
- 2h same-day: "Your appointment in 2 hours"
- Configurable timing per clinic

### 4.4 Post-Consult Follow-ups
- 2-day check-in: 1-5 rating
- 4-5 → Google Review link (clinic-specific)
- 1-3 → Staff escalation
- Track in `post_consultations` table

### 4.5 Escalation & Emergency
- "Speak to staff" → pause bot, notify dashboard
- Red-flag keywords → emergency message + alert
- Dashboard: escalation queue with patient context

### 4.6 Doctor Features
- Morning briefing (7:30 AM WhatsApp)
- Block/unblock dates via WhatsApp command
- View own schedule

---

## Phase 5: Clinic Dashboard (Weeks 6-7)

### 5.1 Real-Time Operator Dashboard
- Today's appointments (confirmed/waitlist/cancelled)
- Live waitlist with position
- Escalation queue (take over chat)
- One-click: block date, promote waitlist, cancel
- Search patients, view history

### 5.2 Analytics
- Booking conversion rate
- Waitlist fill rate
- No-show rate
- Google reviews generated
- Revenue (appointments × fee)

---

## Phase 6: Billing & Subscription (Weeks 7-8)

### 6.1 Tier Plans
| Tier | Monthly | Doctors | Features |
|------|---------|---------|----------|
| Starter | ₹2,999 | 1 | WhatsApp booking, reminders, basic dashboard |
| Growth | ₹4,999 | 3 | + Waitlist, follow-ups, reviews, voice (100 min) |
| Pro | ₹8,999 | 5 | + Unlimited voice, analytics, API access, priority support |

### 6.2 Razorpay Integration
- Subscription creation on signup
- Webhook: payment success/failure, renewal, cancellation
- Grace period (7 days) → suspend automation
- Reactivate on payment

### 6.3 Usage Tracking
- Monthly appointments booked
- WhatsApp messages sent/received
- Voice minutes used
- Enforce tier limits

---

## Phase 7: Polish & Launch (Weeks 8-10)

### 7.1 Testing
- Integration tests per clinic
- Load test: 50 clinics concurrent
- Chaos: Baileys disconnect, Exotel webhook failure, DB failover

### 7.2 Monitoring
- Per-clinic health: `/health/{clinic_id}`
- Alerting: failed jobs, disconnected WhatsApp, failed payments
- Logging: structured JSON, per-clinic correlation IDs

### 7.3 Documentation
- Clinic onboarding guide
- API reference
- Troubleshooting runbooks

---

## Directory Structure (Final)

```
/home/ihsaan/ihsaan/
├── clinic-autopilot-saas/           # Next.js Control Plane
│   ├── apps/
│   │   ├── web/                     # Clinic owner portal
│   │   └── admin/                   # Super-admin dashboard
│   ├── packages/
│   │   ├── db/                      # Prisma schema (control plane)
│   │   ├── ui/                      # Shared components
│   │   └── config/                  # Shared config
│   └── docker-compose.yml
│
├── clinic-autopilot-core/           # Refactored Multi-Tenant Core
│   ├── app/
│   │   ├── main.py                  # FastAPI entry (per-clinic workers)
│   │   ├── core/
│   │   │   ├── database.py          # ClinicDBManager
│   │   │   ├── config.py            # Per-clinic config loader
│   │   │   ├── provisioning.py      # Automated provisioning
│   │   │   └── middleware.py        # Clinic context extraction
│   │   ├── receptionist.py          # Multi-tenant booking engine
│   │   ├── scheduler.py             # Per-clinic APScheduler
│   │   ├── baileys_manager.py       # Multi-session Baileys
│   │   ├── exotel_manager.py        # Per-clinic Exotel
│   │   ├── sarvam_service.py        # TTS (existing)
│   │   ├── admin_api.py             # Internal admin endpoints
│   │   └── ... (existing modules adapted)
│   ├── migrations/                  # Per-clinic schema
│   ├── tests/
│   └── Dockerfile
│
├── provisioning-worker/             # Background provisioning jobs
│   ├── main.py
│   ├── tasks/
│   │   ├── provision_clinic.py
│   │   ├── provision_exotel.py
│   │   └── provision_baileys.py
│   └── Dockerfile
│
└── docker-compose.yml               # Full stack local dev
```

---

## Immediate Next Steps

1. **Set up Next.js SaaS boilerplate** (control plane)
2. **Design control plane Prisma schema**
3. **Build clinic provisioning API** (FastAPI admin)
4. **Create per-clinic DB provisioning script**
5. **Refactor clinic-autopilot to use ClinicDBManager**
6. **Build Baileys multi-session manager**
7. **Integrate Exotel provisioning API**

---

## Questions Before Starting

1. **Domain/hosting**: Do you have a domain for the SaaS (e.g., `autopilot.clinic`) or should we use subdomains on a new domain?
2. **Exotel account**: Do you have an Exotel account with API access for number provisioning, or should we simulate initially?
3. **Razorpay/Stripe**: Which payment gateway? (Razorpay for INR, Stripe for international)
4. **Email provider**: SendGrid, Resend, or AWS SES for transactional emails?
5. **Initial pilot clinics**: How many clinics for beta? (Affects infra sizing)