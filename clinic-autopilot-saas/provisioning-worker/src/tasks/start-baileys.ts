import { prisma } from '../lib/prisma';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

/**
 * Starts a Baileys WhatsApp session for a clinic.
 * This creates a session record and triggers the Baileys manager to start the connection.
 * The actual Baileys connection runs in a separate service (baileys-manager).
 */
export async function startBaileysSession(clinic: {
  id: string;
  slug: string;
  name: string;
  settings: { whatsappNumber?: string } | null;
}): Promise<void> {
  const sessionId = `clinic-${clinic.slug}`;
  const authDir = `/app/data/sessions/${sessionId}`;

  logger.info({ clinicId: clinic.id, sessionId }, 'Starting Baileys session');

  // Create or update Baileys session record
  const session = await prisma.baileysSession.upsert({
    where: { clinicId: clinic.id },
    create: {
      clinicId: clinic.id,
      sessionId,
      status: 'QR_PENDING',
      authData: { authDir },
    },
    update: {
      sessionId,
      status: 'QR_PENDING',
      authData: { authDir },
      qrCode: null,
      qrExpiresAt: null,
      connectedAt: null,
    },
  });

  // The actual Baileys connection is managed by the baileys-manager service
  // which watches for sessions with status 'QR_PENDING' and starts them
  // We just need to ensure the session record exists with correct config

  // Publish a message to Redis to notify the Baileys manager
  await notifyBaileysManager(clinic.id, 'START_SESSION', {
    sessionId,
    authDir,
    clinicName: clinic.name,
  });

  logger.info({ clinicId: clinic.id, sessionId }, 'Baileys session queued for start');
}

export async function stopBaileysSession(clinicId: string): Promise<void> {
  await prisma.baileysSession.update({
    where: { clinicId },
    data: {
      status: 'DISCONNECTED',
      qrCode: null,
      qrExpiresAt: null,
    },
  });

  await notifyBaileysManager(clinicId, 'STOP_SESSION', {});

  logger.info({ clinicId }, 'Baileys session stop requested');
}

export async function restartBaileysSession(clinicId: string): Promise<void> {
  const clinic = await prisma.clinic.findUnique({ where: { id: clinicId } });
  if (!clinic) throw new Error('Clinic not found');

  await stopBaileysSession(clinicId);
  await startBaileysSession(clinic);
}

async function notifyBaileysManager(
  clinicId: string,
  action: 'START_SESSION' | 'STOP_SESSION' | 'RESTART_SESSION',
  payload: Record<string, any>
): Promise<void> {
  // In a real implementation, this would publish to Redis
  // For now, we'll log it and the Baileys manager can poll the database
  logger.info({ clinicId, action, payload }, 'Notifying Baileys manager');
  
  // TODO: Implement Redis pub/sub
  // await redis.publish('baileys:commands', JSON.stringify({ clinicId, action, payload }));
}

export async function updateBaileysSessionStatus(
  clinicId: string,
  status: 'CONNECTING' | 'CONNECTED' | 'DISCONNECTED' | 'FAILED' | 'QR_PENDING',
  data?: { qrCode?: string; qrExpiresAt?: Date; phoneNumber?: string; businessName?: string; authData?: any }
): Promise<void> {
  const updateData: any = { status, lastSeenAt: new Date() };

  if (data?.qrCode) {
    updateData.qrCode = data.qrCode;
    updateData.qrExpiresAt = data.qrExpiresAt || new Date(Date.now() + 5 * 60 * 1000); // 5 min
  }
  if (data?.phoneNumber) updateData.phoneNumber = data.phoneNumber;
  if (data?.businessName) updateData.businessName = data.businessName;
  if (data?.authData) updateData.authData = data.authData;
  if (status === 'CONNECTED') updateData.connectedAt = new Date();

  await prisma.baileysSession.update({
    where: { clinicId },
    data: updateData,
  });

  // If connected, update clinic settings with WhatsApp number
  if (status === 'CONNECTED' && data?.phoneNumber) {
    await prisma.clinicSettings.upsert({
      where: { clinicId },
      create: { clinicId, whatsappNumber: data.phoneNumber },
      update: { whatsappNumber: data.phoneNumber },
    });
  }

  logger.info({ clinicId, status }, 'Baileys session status updated');
}