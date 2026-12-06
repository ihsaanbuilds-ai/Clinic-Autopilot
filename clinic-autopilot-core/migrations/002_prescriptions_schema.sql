-- Prescriptions & Drug Database Schema
-- Run after 001_billing_schema.sql

-- ============================================================
-- DRUGS TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS drugs (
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
    contraindicated_with JSONB,  -- drug_id -> severity mapping
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_drugs_generic_name ON drugs(generic_name);
CREATE INDEX IF NOT EXISTS idx_drugs_class ON drugs(drug_class);
CREATE INDEX IF NOT EXISTS idx_drugs_schedule ON drugs(schedule);

-- ============================================================
-- DRUG INTERACTIONS TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS drug_interactions (
    id SERIAL PRIMARY KEY,
    drug_a_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    drug_b_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    severity VARCHAR(20) NOT NULL
        CHECK (severity IN ('contraindicated', 'major', 'moderate', 'minor')),
    mechanism TEXT,
    clinical_effect TEXT,
    management TEXT,
    evidence_level VARCHAR(20),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(drug_a_id, drug_b_id)
);

CREATE INDEX IF NOT EXISTS idx_drug_interactions_a ON drug_interactions(drug_a_id);
CREATE INDEX IF NOT EXISTS idx_drug_interactions_b ON drug_interactions(drug_b_id);
CREATE INDEX IF NOT EXISTS idx_drug_interactions_severity ON drug_interactions(severity);

-- ============================================================
-- PRESCRIPTIONS TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS prescriptions (
    id SERIAL PRIMARY KEY,
    appointment_id INTEGER REFERENCES appointments(id) ON DELETE SET NULL,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE RESTRICT,
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE RESTRICT,
    medicines JSONB NOT NULL DEFAULT '[]',
    notes TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'active'
        CHECK (status IN ('draft', 'active', 'completed', 'cancelled', 'expired')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    issued_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_prescriptions_patient_id ON prescriptions(patient_id);
CREATE INDEX IF NOT EXISTS idx_prescriptions_doctor_id ON prescriptions(doctor_id);
CREATE INDEX IF NOT EXISTS idx_prescriptions_appointment_id ON prescriptions(appointment_id);
CREATE INDEX IF NOT EXISTS idx_prescriptions_status ON prescriptions(status);
CREATE INDEX IF NOT EXISTS idx_prescriptions_created_at ON prescriptions(created_at);

-- ============================================================
-- DRUG INTERACTIONS TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS drug_interactions (
    id SERIAL PRIMARY KEY,
    drug_a_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    drug_b_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    severity VARCHAR(20) NOT NULL
        CHECK (severity IN ('contraindicated', 'major', 'moderate', 'minor')),
    mechanism TEXT,
    clinical_effect TEXT,
    management TEXT,
    evidence_level VARCHAR(20),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(drug_a_id, drug_b_id)
);

CREATE INDEX IF NOT EXISTS idx_drug_interactions_a ON drug_interactions(drug_a_id);
CREATE INDEX IF NOT EXISTS idx_drug_interactions_b ON drug_interactions(drug_b_id);
CREATE INDEX IF NOT EXISTS idx_drug_interactions_severity ON drug_interactions(severity);

-- ============================================================
-- REFILL REQUESTS TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS refill_requests (
    id SERIAL PRIMARY KEY,
    prescription_id INTEGER NOT NULL REFERENCES prescriptions(id) ON DELETE CASCADE,
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE RESTRICT,
    pharmacy_id INTEGER,
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'denied', 'dispensed', 'cancelled')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_by INTEGER REFERENCES doctors(id) ON DELETE SET NULL,
    approved_at TIMESTAMPTZ,
    denied_by INTEGER REFERENCES doctors(id) ON DELETE SET NULL,
    denied_at TIMESTAMPTZ,
    denial_reason TEXT,
    dispensed_at TIMESTAMPTZ,
    dispensed_by INTEGER REFERENCES doctors(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_refill_requests_prescription ON refill_requests(prescription_id);
CREATE INDEX IF NOT EXISTS idx_refill_requests_patient ON refill_requests(patient_id);
CREATE INDEX IF NOT EXISTS idx_refill_requests_status ON refill_requests(status);
CREATE INDEX IF NOT EXISTS idx_refill_requests_requested_at ON refill_requests(requested_at);

-- ============================================================
-- PATIENT ALLERGIES (ADD TO PATIENTS TABLE)
-- ============================================================

ALTER TABLE patients ADD COLUMN IF NOT EXISTS allergies TEXT;
ALTER TABLE patients ADD COLUMN IF NOT EXISTS language VARCHAR(10) DEFAULT 'en';

-- ============================================================
-- TRIGGERS FOR UPDATED_AT
-- ============================================================

CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

DROP TRIGGER IF EXISTS update_prescriptions_updated_at ON prescriptions;
CREATE TRIGGER update_prescriptions_updated_at
    BEFORE UPDATE ON prescriptions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_drugs_updated_at ON drugs;
CREATE TRIGGER update_drugs_updated_at
    BEFORE UPDATE ON drugs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_refill_requests_updated_at ON refill_requests;
CREATE TRIGGER update_refill_requests_updated_at
    BEFORE UPDATE ON refill_requests
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ============================================================
-- SAMPLE DRUG DATA (Run separately to populate)
-- ============================================================

/*
-- Sample drugs (run separately to populate)
INSERT INTO drugs (generic_name, brand_names, strength, dosage_form, route, drug_class, schedule, indications, contraindications, side_effects, dosage_adult, dosage_pediatric) VALUES
('Amoxicillin', '["Amoxil", "Trimox", "Moxatag"]', '500mg', 'capsule', 'PO', 'Antibiotic', 'OTC', '["Bacterial infections"]', '["Penicillin allergy"]', '["Diarrhea", "Nausea", "Rash"]', '500mg TID x 7 days', '25mg/kg/day divided TID'),
('Azithromycin', '["Zithromax", "Z-Pak"]', '500mg', 'tablet', 'PO', 'Antibiotic', 'OTC', '["Atypical pneumonia", "Pharyngitis"]', '["Macrolide allergy"]', '["GI upset", "QT prolongation"]', '500mg day 1, then 250mg daily x 4 days', '10mg/kg day 1, then 5mg/kg x 4 days'),
('Metformin', '["Glucophage", "Fortamet"]', '500mg', 'tablet', 'PO', 'Antidiabetic', 'OTC', '["Type 2 DM"]', '["Renal impairment", "Metabolic acidosis"]', '["GI upset", "B12 deficiency"]', '500mg BID, max 2550mg/day', 'Not recommended <10yo'),
('Amlodipine', '["Norvasc", "Amvaz"]', '5mg', 'tablet', 'PO', 'Calcium channel blocker', 'OTC', '["HTN", "Angina"]', '["Severe aortic stenosis"]', '["Edema", "Dizziness", "Flushing"]', '5mg OD, max 10mg', 'Not recommended <6yo'),
('Paracetamol', '["Tylenol", "Panadol", "Calpol"]', '500mg', 'tablet', 'PO', 'Analgesic/Antipyretic', 'OTC', '["Pain", "Fever"]', '["Severe hepatic impairment"]', '["Hepatotoxicity (overdose)"]', '500mg-1g Q4-6H, max 4g/day', '10-15mg/kg Q4-6H, max 75mg/kg/day'),
('Ibuprofen', '["Advil", "Motrin", "Brufen"]', '400mg', 'tablet', 'PO', 'NSAID', 'OTC', '["Pain", "Inflammation", "Fever"]', '["Active GI bleed", "Severe HF", "CKD"]', '["GI bleed", "Renal impairment"]', '400mg TID, max 1.2g/day OTC', '5-10mg/kg Q6-8H, max 40mg/kg/day'),
('Pantoprazole', '["Protonix", "Pantocid"]', '40mg', 'tablet', 'PO', 'PPI', 'OTC', '["GERD", "Ulcer prophylaxis"]', '["Hypersensitivity"]', '["Diarrhea", "Headache", "B12 deficiency"]', '40mg OD 30min before breakfast', 'Not recommended <5yo'),
('Cetirizine', '["Zyrtec", "Cetzine"]', '10mg', 'tablet', 'PO', 'Antihistamine', 'OTC', '["Allergic rhinitis", "Urticaria"]', '["Severe renal impairment"]', '["Drowsiness", "Dry mouth"]', '10mg OD', '5mg OD (6-12yo), 2.5mg OD (2-5yo)'),
('Vitamin D3', '["D-Rise", "Calcirol", "Uprise"]', '60000 IU', 'sachet', 'PO', 'Vitamin', 'OTC', '["Vitamin D deficiency"]', '["Hypercalcemia", "Sarcoidosis"]', '["Hypercalcemia", "Nausea"]', '60000 IU weekly x 8 weeks', 'Not recommended <12yo');

-- Sample interactions
INSERT INTO drug_interactions (drug_a_id, drug_b_id, severity, mechanism, clinical_effect, management) VALUES
((SELECT id FROM drugs WHERE generic_name='Metformin'), (SELECT id FROM drugs WHERE generic_name='Ibuprofen'), 'moderate', 'Reduced renal clearance', 'Increased metformin levels, lactic acidosis risk', 'Monitor renal function, consider dose reduction'),
((SELECT id FROM drugs WHERE generic_name='Metformin'), (SELECT id FROM drugs WHERE generic_name='Cetirizine'), 'minor', 'Competition for renal tubular secretion', 'Slightly increased cetirizine levels', 'Monitor for increased sedation'),
((SELECT id FROM drugs WHERE generic_name='Amlodipine'), (SELECT id FROM drugs WHERE generic_name='Ibuprofen'), 'moderate', 'NSAIDs reduce antihypertensive effect', 'Reduced BP control', 'Monitor BP, consider alternative analgesic'),
((SELECT id FROM drugs WHERE generic_name='Cetirizine'), (SELECT id FROM drugs WHERE generic_name='Paracetamol'), 'minor', 'Additive CNS depression', 'Increased sedation', 'Advise caution with driving');
*/

-- ============================================================
-- VERIFICATION QUERIES
-- ============================================================

-- Check tables created
-- \dt drugs prescriptions drug_interactions refill_requests

-- Test interaction check
-- SELECT * FROM drug_interactions di
-- JOIN drugs d1 ON di.drug_a_id = d1.id
-- JOIN drugs d2 ON di.drug_b_id = d2.id
-- WHERE d1.generic_name = 'Metformin' AND d2.generic_name = 'Ibuprofen';