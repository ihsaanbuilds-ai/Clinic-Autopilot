# Prescription Management System - Specification

## Overview
Digital prescription management system integrated with Clinic Autopilot's existing appointment, patient, and doctor modules.

## Core Features

### 1. Smart Prescription Writer
- **Voice/Text input**: "Prescribe Amoxicillin 500mg TID for 7 days" → formatted Rx
- **Template library**: Common prescriptions (antibiotics, antihypertensives, etc.)
- **Auto-formatting**: Dosage, frequency, duration, route, instructions
- **Voice input**: Doctor speaks → formatted Rx generated

### 2. Drug Interaction Engine
- **Real-time checks**: Against patient's active medications
- **Severity levels**: Contraindicated / Major / Moderate / Minor
- **Allergy cross-check**: Patient allergies vs prescribed drugs
- **Duplicate therapy detection**: Same class duplicates

### 3. Refill Management
- **Refill tracking**: Remaining refills, expiry dates
- **Auto-refill requests**: Patient requests → doctor approval → pharmacy
- **Refill reminders**: Patient notifications when due
- **Controlled substance tracking**: Schedule II-V compliance

### 4. Digital Prescription Sharing
- **WhatsApp/Email delivery**: Formatted PDF + QR code
- **Pharmacy direct send**: Secure transmission to partnered pharmacies
- **Patient portal access**: View/download all prescriptions
- **Print-ready format**: Standard Rx format for printing

### 5. Drug Interaction Alerts
- **Real-time warnings**: During prescription creation
- **Severity levels**: Contraindicated / Major / Moderate / Minor
- **Alternative suggestions**: Safer alternatives when interactions detected

---

## Data Models

### Prescription
```python
Prescription:
    id: int
    appointment_id: int (FK)
    doctor_id: int (FK)
    patient_id: int (FK)
    medicines: JSON[
        {
            name: str
            strength: str
            dosage_form: str
            dose: str
            frequency: str  # TID, BID, OD, etc.
            duration: str   # "7 days", "30 days"
            route: str      # PO, IV, IM, topical
            instructions: str
            quantity: int
            refills_allowed: int
            is_controlled: bool
            schedule: str   # Schedule II-V
        }
    ]
    notes: str
    status: active/completed/cancelled
    created_at: datetime
    issued_at: datetime
    expires_at: datetime
```

### Drug Interaction
```python
DrugInteraction:
    drug_a: str
    drug_b: str
    severity: contraindicated/major/moderate/minor
    mechanism: str
    clinical_effect: str
    management: str
    evidence_level: str
```

### Refill Request
```python
RefillRequest:
    prescription_id: int
    patient_id: int
    pharmacy_id: int (optional)
    requested_at: datetime
    status: pending/approved/denied/dispensed
    approved_by: doctor_id
    approved_at: datetime
    dispensed_at: datetime
    notes: str
```

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/prescriptions` | POST | Create prescription |
| `/api/prescriptions/{id}` | GET | Get prescription details |
| `/api/prescriptions/patient/{phone}` | GET | Patient's prescriptions |
| `/api/prescriptions/{id}/interactions` | GET | Drug interaction check |
| `/api/prescriptions/{id}/refill` | POST | Request refill |
| `/api/prescriptions/{id}/refills` | GET | Refill history |
| `/api/prescriptions/{id}/share` | POST | Share via WhatsApp/Email |
| `/api/prescriptions/{id}/pdf` | GET | Generate PDF |
| `/api/drugs/interactions` | POST | Check drug interactions |
| `/api/drugs/search` | GET | Search drug database |
| `/api/refills/requests` | GET | Pending refill requests (doctor) |
| `/api/refills/requests/{id}/approve` | POST | Approve refill |
| `/api/refills/requests/{id}/deny` | POST | Deny refill |

---

## Drug Database Schema

```sql
CREATE TABLE drugs (
    id SERIAL PRIMARY KEY,
    generic_name VARCHAR(255) NOT NULL,
    brand_names TEXT[],
    strength VARCHAR(100),
    dosage_form VARCHAR(50),
    route VARCHAR(50),
    drug_class VARCHAR(100),
    schedule VARCHAR(20),  -- Schedule I-V, OTC
    pregnancy_category VARCHAR(10),
    indications TEXT[],
    contraindications TEXT[],
    side_effects TEXT[],
    dosage_adult TEXT,
    dosage_pediatric TEXT,
    contraindicated_with JSONB,  -- drug_id -> severity
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_drugs_generic_name ON drugs(generic_name);
CREATE INDEX idx_drugs_class ON drugs(drug_class);
```

---

## Integration Points

### With Existing Modules
- **Appointments**: Prescriptions linked to appointment_id
- **Patients**: Patient history, allergies, active medications
- **Doctors**: Prescriber info, signature, license
- **Payments**: Prescription fees, pharmacy billing
- **Notifications**: WhatsApp/Email for refills, ready notifications
- **Analytics**: Prescription trends, drug usage, compliance

### External Integrations (Future)
- **Pharmacy APIs**: Direct Rx transmission
- **Drug databases**: FDA/India drug databases
- **Interaction APIs**: Medscape, Micromedex integration

---

## UI/UX Requirements

### Doctor View
- **Prescription Writer**: Voice/text input → formatted Rx
- **Interaction Alerts**: Real-time warnings during prescribing
- **Template Library**: Quick-select common prescriptions
- **Patient History**: View allergies, current meds, past Rx
- **Refill Dashboard**: Pending/approved/denied requests

### Patient View
- **Prescription List**: Active/past prescriptions
- **Medication Schedule**: Visual timeline with reminders
- **Refill Requests**: One-tap refill requests
- **Pharmacy Locator**: Nearby pharmacies with stock
- **Medication Adherence**: Tracking + streaks

---

## Compliance & Security

- **HIPAA/GDPR**: Encryption at rest/transit
- **Audit Trail**: All Rx actions logged
- **Access Control**: Role-based (doctor/staff/patient)
- **Audit Logs**: Immutable prescription history
- **Digital Signature**: Doctor e-signature on Rx
- **Controlled Substances**: Schedule II-V tracking per DEA/CDSCO

---

## Implementation Phases

### Phase 1: Core (Week 1-2)
- [ ] Prescription CRUD API
- [ ] Basic writer with templates
- [ ] Patient prescription history
- [ ] PDF generation

### Phase 2: Intelligence (Week 2-3)
- [ ] Drug database seeding (1000+ drugs)
- [ ] Interaction engine
- [ ] Allergy checking
- [ ] Allergy alerts in writer

### Phase 3: Refills & Sharing (Week 3-4)
- [ ] Refill request flow
- [ ] WhatsApp/Email sharing
- [ ] PDF generation with QR
- [ ] Pharmacy notification webhook

### Phase 4: Advanced (Week 4-5)
- [ ] Voice prescription writer
- [ ] Drug interaction alerts in real-time
- [ ] Refill automation
- [ ] Analytics dashboard

---

## Success Metrics

| Metric | Target |
|--------|--------|
| Prescription creation time | < 30 seconds |
| Interaction check latency | < 200ms |
| Refill approval time | < 5 minutes |
| Patient satisfaction | > 4.5/5 |
| Prescription error rate | < 0.1% |
| Refill adherence rate | > 80% |