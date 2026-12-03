import pino from 'pino';
import { baileysSessionManager } from './services/baileys-session-manager';
import { prisma } from './lib/prisma';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

logger.info('Starting Clinic Autopilot Baileys Manager');

// Override the message handler with actual clinic-core integration
baileysSessionManager['messageHandler'] = async (clinicId: string, message: any) => {
  // Forward message to the clinic's core service
  // In production, this would call the clinic-core API or message queue
  logger.debug({ clinicId, from: message.key.remoteJid }, 'Message received for clinic');
  
  // TODO: Forward to clinic-core service via HTTP or message queue
  // await forwardToClinicCore(clinicId, message);
};

// Initialize all sessions on startup
await baileysSessionManager.initializeAllSessions();

// Health check interval - restart stale sessions
setInterval(async () => {
  try {
    await baileysSessionManager.healthCheck();
  } catch (error) {
    logger.error({ err: error }, 'Health check failed');
  }
}, 60000); // Every minute

// Periodic session status sync with database
setInterval(async () => {
  try {
    const sessions = await prisma.baileysSession.findMany({
      where: {
        status: { in: ['QR_PENDING', 'CONNECTING', 'CONNECTED'] },
      },
    });

    for (const session of sessions) {
      const managerStatus = baileysSessionManager.getSessionStatus(session.clinicId);
      if (managerStatus && managerStatus !== session.status) {
        logger.info({ clinicId: session.clinicId, managerStatus, dbStatus: session.status }, 'Status mismatch detected');
        // Could trigger restart if needed
      }
    }
  } catch (error) {
    logger.error({ err: error }, 'Status sync failed');
  }
}, 30000); // Every 30 seconds

const shutdown = async (signal: string) => {
  logger.info({ signal }, 'Shutting down Baileys Manager');
  
  // Stop all sessions gracefully
  for (const clinicId of baileysSessionManager.getActiveSessions()) {
    await baileysSessionManager.stopSession(clinicId);
  }
  
  await prisma.$disconnect();
  process.exit(0);
};

process.on('SIGINT', () => void shutdown('SIGINT'));
process.on('SIGTERM', () => void shutdown('SIGTERM'));

process.on('unhandledRejection', (reason) => {
  logger.error({ reason }, 'Unhandled promise rejection');
});

process.on('uncaughtException', (error) => {
  logger.error({ err: error }, 'Uncaught exception');
  process.exit(1);
});

logger.info('Baileys Manager is running');