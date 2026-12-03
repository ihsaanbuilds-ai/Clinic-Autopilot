import { Pool } from 'pg';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

interface ClinicData {
  clinicName: string;
  timezone: string;
  defaultFeePaise: number;
  doctorName: string;
  doctorSpecialty: string;
  doctorFeePaise: number;
  doctorPhone?: string;
  workingHours: Record<string, { open: string; close: string; closed: boolean }>;
}

/**
 * Seeds initial data into a newly created clinic database.
 * Creates: default doctor, working hours, clinic settings.
 */
export async function seedClinicData(clinicDbUrl: string, clinic: {
  id: string;
  name: string;
  slug: string;
  timezone: string;
  settings: { defaultFeePaise?: number; clinicPhone?: string; clinicAddress?: string; clinicEmail?: string } | null;
}): Promise<void> {
  const pool = new Pool({ connectionString: clinicDbUrl });

  try {
    const clinicData = buildClinicData(clinic);
    await seedDoctors(pool, clinicData);
    await seedDoctorHours(pool, clinicData);
    await seedSettings(pool, clinicData);
    await seedLicense(pool, clinicData);

    logger.info({ clinicId: clinic.id }, 'Clinic data seeded successfully');
  } catch (error) {
    logger.error({ err: error, clinicId: clinic.id }, 'Failed to seed clinic data');
    throw error;
  } finally {
    await pool.end();
  }
}

function buildClinicData(clinic: any): ClinicData {
  const settings = clinic.settings || {};
  
  return {
    clinicName: clinic.name,
    timezone: clinic.timezone,
    defaultFeePaise: settings.defaultFeePaise || 50000, // ₹500 default
    doctorName: 'Dr. Primary',
    doctorSpecialty: 'General Medicine',
    doctorFeePaise: settings.defaultFeePaise || 50000,
    doctorPhone: settings.clinicPhone,
    workingHours: {
      monday: { open: '09:00', close: '17:30', closed: false },
      tuesday: { open: '09:00', close: '17:30', closed: false },
      wednesday: { open: '09:00', close: '17:30', closed: false },
      thursday: { open: '09:00', close: '17:30', closed: false },
      friday: { open: '09:00', close: '17:30', closed: false },
      saturday: { open: '09:00', close: '13:00', closed: false },
      sunday: { open: '09:00', close: '13:00', closed: true },
    },
  };
}

async function seedDoctors(pool: Pool, data: ClinicData): Promise<void> {
  // Insert default doctor
  await pool.query(
    `INSERT INTO doctors (name, specialty, fee_paise, consult_minutes, phone, active, created_at)
     VALUES ($1, $2, $3, 15, $4, true, NOW())
     ON CONFLICT DO NOTHING`,
    [data.doctorName, data.doctorSpecialty, data.doctorFeePaise, data.doctorPhone]
  );

  logger.debug({ doctorName: data.doctorName }, 'Default doctor created');
}

async function seedDoctorHours(pool: Pool, data: ClinicData): Promise<void> {
  // Get doctor ID
  const doctorResult = await pool.query('SELECT id FROM doctors WHERE name = $1 LIMIT 1', [data.doctorName]);
  if (doctorResult.rows.length === 0) {
    throw new Error('Doctor not found after seeding');
  }
  const doctorId = doctorResult.rows[0].id;

  const dayMap: Record<string, number> = {
    sunday: 0, monday: 1, tuesday: 2, wednesday: 3,
    thursday: 4, friday: 5, saturday: 6,
  };

  for (const [day, hours] of Object.entries(data.workingHours)) {
    if (hours.closed) continue;

    const startMin = timeToMinutes(hours.open);
    const endMin = timeToMinutes(hours.close);

    await pool.query(
      `INSERT INTO doctor_hours (doctor_id, weekday, start_min, end_min)
       VALUES ($1, $2, $3, $4)
       ON CONFLICT DO NOTHING`,
      [doctorId, dayMap[day], startMin, endMin]
    );
  }

  logger.debug({ doctorId, daysSeeded: Object.keys(data.workingHours).length }, 'Doctor hours seeded');
}

async function seedSettings(pool: Pool, data: ClinicData): Promise<void> {
  const settings = [
    { key: 'clinic_name', value: JSON.stringify(data.clinicName) },
    { key: 'timezone', value: JSON.stringify(data.timezone) },
    { key: 'default_fee_paise', value: JSON.stringify(data.defaultFeePaise) },
    { key: 'currency', value: JSON.stringify('INR') },
    { key: 'language', value: JSON.stringify('en') },
    { key: 'google_review_url', value: JSON.stringify('') },
    { key: 'emergency_numbers', value: JSON.stringify(['108', '102', '112']) },
    { key: 'reminder_24h_enabled', value: JSON.stringify(true) },
    { key: 'reminder_2h_enabled', value: JSON.stringify(true) },
    { key: 'followup_enabled', value: JSON.stringify(true) },
    { key: 'followup_days_after', value: JSON.stringify(2) },
    { key: 'waitlist_offer_ttl_minutes', value: JSON.stringify(30) },
    { key: 'slot_hold_minutes', value: JSON.stringify(10) },
  ];

  for (const setting of settings) {
    await pool.query(
      `INSERT INTO settings (key, value, updated_at) VALUES ($1, $2, NOW())
       ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = NOW()`,
      [setting.key, setting.value]
    );
  }

  logger.debug({ settingsCount: settings.length }, 'Clinic settings seeded');
}

async function seedLicense(pool: Pool, data: ClinicData): Promise<void> {
  // License table has single row with id=1
  await pool.query(
    `INSERT INTO license (id, clinic_slug, plan, status, expires_at, grace_until, updated_at)
     VALUES (1, $1, 'TRIAL', 'active', NOW() + INTERVAL '14 days', NOW() + INTERVAL '21 days', NOW())
     ON CONFLICT (id) DO UPDATE SET 
       clinic_slug = $1, 
       plan = 'TRIAL', 
       status = 'active',
       expires_at = NOW() + INTERVAL '14 days',
       grace_until = NOW() + INTERVAL '21 days',
       updated_at = NOW()`,
    [data.clinicName.toLowerCase().replace(/\s+/g, '-')]
  );

  logger.debug('License seeded');
}

function timeToMinutes(time: string): number {
  const [hours, minutes] = time.split(':').map(Number);
  return hours * 60 + minutes;
}