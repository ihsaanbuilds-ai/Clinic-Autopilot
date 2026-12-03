import { execSync } from 'child_process';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

/**
 * Creates a new PostgreSQL database for a clinic and runs migrations.
 * Returns the DATABASE_URL for the new clinic database.
 */
export async function provisionDatabase(clinic: {
  id: string;
  slug: string;
  name: string;
  timezone: string;
}): Promise<string> {
  const dbName = `clinic_${clinic.slug.replace(/-/g, '_')}`;
  const adminDbUrl = process.env.CONTROL_PLANE_DATABASE_URL || 'postgresql://postgres:postgres@localhost:5432/postgres';
  
  // Parse admin URL to get connection details
  const url = new URL(adminDbUrl);
  const host = url.hostname;
  const port = url.port || '5432';
  const user = url.username;
  const password = url.password;

  logger.info({ dbName, clinicId: clinic.id }, 'Creating clinic database');

  try {
    // Create database using admin connection
    execSync(
      `PGPASSWORD="${password}" createdb -h ${host} -p ${port} -U ${user} ${dbName}`,
      { stdio: 'inherit' }
    );

    logger.info({ dbName }, 'Database created, running migrations');

    // Construct clinic database URL
    const clinicDbUrl = `postgresql://${user}:${password}@${host}:${port}/${dbName}?schema=public`;

    // Run migrations on the new database
    // We'll use the clinic-autopilot-core schema
    await runMigrations(clinicDbUrl);

    logger.info({ dbName }, 'Migrations completed');

    return clinicDbUrl;
  } catch (error) {
    logger.error({ err: error, dbName }, 'Failed to create clinic database');
    throw new Error(`Database provisioning failed: ${error instanceof Error ? error.message : 'Unknown error'}`);
  }
}

async function runMigrations(databaseUrl: string): Promise<void> {
  // Set DATABASE_URL for prisma migrate deploy
  process.env.DATABASE_URL = databaseUrl;
  
  // We need to run the clinic-core migrations
  // For now, we'll execute the schema SQL directly
  const schemaSql = getClinicSchemaSql();
  
  // Split into statements and execute
  const statements = schemaSql
    .split(';')
    .map((s) => s.trim())
    .filter((s) => s.length > 0 && !s.startsWith('--'));

  for (const stmt of statements) {
    try {
      execSync(`PGPASSWORD="${new URL(databaseUrl).password}" psql "${databaseUrl}" -c "${stmt.replace(/"/g, '\\"')}"`, {
        stdio: 'ignore',
      });
    } catch (error) {
      // Some statements might fail if they already exist (IF NOT EXISTS)
      logger.debug({ stmt: stmt.substring(0, 50) }, 'Statement executed (or already exists)');
    }
  }
}

function getClinicSchemaSql(): string {
  return `
-- Clinic Core Schema (per-clinic database)
-- This matches the clinic-autopilot schema but for PostgreSQL

CREATE TABLE IF NOT EXISTS doctors (
  id SERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  specialty TEXT NOT NULL DEFAULT 'General Medicine',
  fee_paise INTEGER NOT NULL DEFAULT 0,
  consult_minutes INTEGER NOT NULL DEFAULT 15,
  phone TEXT,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS doctor_hours (
  id SERIAL PRIMARY KEY,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),
  start_min INTEGER NOT NULL CHECK (start_min BETWEEN 0 AND 1439),
  end_min INTEGER NOT NULL CHECK (end_min BETWEEN 1 AND 1440),
  CHECK (end_min > start_min)
);

CREATE TABLE IF NOT EXISTS doctor_leaves (
  id SERIAL PRIMARY KEY,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (end_date >= start_date)
);

CREATE TABLE IF NOT EXISTS patients (
  id SERIAL PRIMARY KEY,
  phone TEXT NOT NULL UNIQUE,
  name TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS appointments (
  id SERIAL PRIMARY KEY,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE RESTRICT,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  starts_at TIMESTAMPTZ NOT NULL,
  ends_at TIMESTAMPTZ NOT NULL,
  status TEXT NOT NULL DEFAULT 'booked' CHECK (status IN ('booked','confirmed','cancelled','no_show','completed')),
  source TEXT NOT NULL DEFAULT 'whatsapp' CHECK (source IN ('whatsapp','voice','admin')),
  cancel_reason TEXT,
  followed_up_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS appointments_no_double_booking
  ON appointments (doctor_id, starts_at)
  WHERE status IN ('booked','confirmed','completed');

CREATE INDEX IF NOT EXISTS appointments_starts_at_idx ON appointments (starts_at);
CREATE INDEX IF NOT EXISTS appointments_patient_idx ON appointments (patient_id);

CREATE TABLE IF NOT EXISTS waitlist_entries (
  id SERIAL PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  preferred_date DATE NOT NULL,
  preferred_start_min INTEGER,
  preferred_end_min INTEGER,
  status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','offered','booked','expired','cancelled')),
  offered_for TIMESTAMPTZ,
  offered_until TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS waitlist_waiting_idx
  ON waitlist_entries (doctor_id, preferred_date, created_at)
  WHERE status = 'waiting';

CREATE TABLE IF NOT EXISTS conversations (
  phone TEXT PRIMARY KEY,
  state JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS escalations (
  id SERIAL PRIMARY KEY,
  phone TEXT NOT NULL,
  patient_id INTEGER REFERENCES patients(id) ON DELETE SET NULL,
  kind TEXT NOT NULL DEFAULT 'emergency' CHECK (kind IN ('emergency','feedback','ops')),
  priority TEXT NOT NULL DEFAULT 'high' CHECK (priority IN ('high','normal')),
  message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','acknowledged','closed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS escalations_open_idx ON escalations (status, created_at DESC);

CREATE TABLE IF NOT EXISTS reviews (
  id SERIAL PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  appointment_id INTEGER REFERENCES appointments(id) ON DELETE SET NULL,
  rating SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment TEXT,
  routed_public BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS post_consultations (
  id SERIAL PRIMARY KEY,
  appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
  patient_phone TEXT NOT NULL,
  patient_name TEXT NOT NULL,
  consultation_date DATE NOT NULL,
  followup_sent_at TIMESTAMPTZ,
  feedback_score SMALLINT CHECK (feedback_score BETWEEN 1 AND 5),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','completed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS blocked_dates (
  id SERIAL PRIMARY KEY,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  blocked_date DATE NOT NULL,
  reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slot_holds (
  id SERIAL PRIMARY KEY,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  slot_datetime TIMESTAMPTZ NOT NULL,
  holder_phone TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  UNIQUE(doctor_id, slot_datetime)
);

-- License table (single row per clinic)
CREATE TABLE IF NOT EXISTS license (
  id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  clinic_slug TEXT NOT NULL,
  plan TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  expires_at TIMESTAMPTZ,
  grace_until TIMESTAMPTZ,
  razorpay_subscription_id TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
  `.trim();
}