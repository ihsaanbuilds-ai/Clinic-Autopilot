import { prisma } from '../lib/prisma';
import { provisionDatabase } from './provision-database';
import { provisionExotel } from './provision-exotel';
import { startBaileysSession } from './start-baileys';
import { seedClinicData } from './seed-clinic-data';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

export interface ProvisionClinicInput {
  clinicId: string;
}

export async function provisionClinic({ clinicId }: ProvisionClinicInput): Promise<void> {
  const clinic = await prisma.clinic.findUnique({
    where: { id: clinicId },
    include: { settings: true, subscription: true },
  });

  if (!clinic) {
    throw new Error(`Clinic ${clinicId} not found`);
  }

  logger.info({ clinicId, clinicName: clinic.name }, 'Starting clinic provisioning');

  // Update provisioning log
  await updateProvisioningStep(clinicId, 'database_created', 'in_progress');
  
  try {
    // Step 1: Create per-clinic database and run migrations
    const clinicDbUrl = await provisionDatabase(clinic);
    logger.info({ clinicId, clinicDbUrl }, 'Database provisioned');

    await updateProvisioningStep(clinicId, 'database_created', 'completed');

    // Step 2: Seed initial clinic data (doctors, hours, fees)
    await seedClinicData(clinicDbUrl, clinic);
    logger.info({ clinicId }, 'Clinic data seeded');

    // Step 3: Provision Exotel number
    await updateProvisioningStep(clinicId, 'exotel_provisioned', 'in_progress');
    await provisionExotel(clinic);
    await updateProvisioningStep(clinicId, 'exotel_provisioned', 'completed');
    logger.info({ clinicId }, 'Exotel provisioned');

    // Step 4: Start Baileys WhatsApp session
    await updateProvisioningStep(clinicId, 'baileys_started', 'in_progress');
    await startBaileysSession(clinic);
    await updateProvisioningStep(clinicId, 'baileys_started', 'completed');
    logger.info({ clinicId }, 'Baileys session started');

    // Mark clinic as active
    await prisma.clinic.update({
      where: { id: clinicId },
      data: { status: 'ACTIVE' },
    });

    // Complete provisioning log
    await prisma.provisioningLog.update({
      where: { clinicId },
      data: {
        status: 'COMPLETED',
        completedAt: new Date(),
        currentStep: 'completed',
      },
    });

    // Audit log
    await prisma.auditLog.create({
      data: {
        clinicId,
        action: 'CLINIC_PROVISIONED',
        metadata: { clinicDbUrl },
      },
    });

    logger.info({ clinicId }, 'Clinic provisioning completed successfully');
  } catch (error) {
    logger.error({ err: error, clinicId }, 'Clinic provisioning failed');

    await prisma.provisioningLog.update({
      where: { clinicId },
      data: {
        status: 'FAILED',
        error: error instanceof Error ? error.message : 'Unknown error',
        completedAt: new Date(),
      },
    });

    await prisma.clinic.update({
      where: { id: clinicId },
      data: { status: 'FAILED' },
    });

    throw error;
  }
}

async function updateProvisioningStep(
  clinicId: string,
  step: string,
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
): Promise<void> {
  const log = await prisma.provisioningLog.findUnique({ where: { clinicId } });
  if (!log) return;

  const steps = (log.steps as Array<{ step: string; status: string; timestamp: string | null; error?: string }>) || [];
  const stepIndex = steps.findIndex((s) => s.step === step);
  
  if (stepIndex >= 0) {
    steps[stepIndex] = {
      ...steps[stepIndex],
      status,
      timestamp: status === 'in_progress' ? new Date().toISOString() : steps[stepIndex].timestamp,
    };
  }

  await prisma.provisioningLog.update({
    where: { clinicId },
    data: {
      steps,
      currentStep: step,
      status: status === 'failed' ? 'FAILED' : log.status,
      error: status === 'failed' ? `Failed at step: ${step}` : log.error,
    },
  });
}