import pino from 'pino';
import { closeQueues } from './queue';
import './workers/provision-clinic.worker';
import './workers/release-clinic.worker';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

logger.info('Starting Clinic Autopilot Provisioning Worker');

logger.info('Workers registered:');
logger.info('  - provision-clinic');
logger.info('  - release-clinic');

const shutdown = async (signal: string) => {
  logger.info({ signal }, 'Shutting down provisioning worker');
  await closeQueues();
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

logger.info('Provisioning worker is running and waiting for jobs...');