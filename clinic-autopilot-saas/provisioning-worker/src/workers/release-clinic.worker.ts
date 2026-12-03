import { Worker, Job } from 'bullmq';
import { prisma } from '../lib/prisma';
import { releaseExotelNumber } from '../tasks/provision-exotel';
import { stopBaileysSession } from '../tasks/start-baileys';
import pino from 'pino';
import { redisConnection, QUEUES } from '../queue';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

export const releaseClinicWorker = new Worker<{ clinicId: string; reason: string }>(
  QUEUES.RELEASE_CLINIC,
  async (job: Job<{ clinicId: string; reason: string }>) => {
    const { clinicId, reason } = job.data;
    logger.info({ clinicId, jobId: job.id, reason }, 'Processing release clinic job');

    try {
      // Stop Baileys session
      await stopBaileysSession(clinicId);
      logger.info({ clinicId }, 'Baileys session stopped');

      // Release Exotel number
      await releaseExotelNumber(clinicId);
      logger.info({ clinicId }, 'Exotel number released');

      // Update clinic status
      await prisma.clinic.update({
        where: { id: clinicId },
        data: { status: 'CANCELLED' },
      });

      // Update subscription
      await prisma.subscription.update({
        where: { clinicId },
        data: {
          status: 'CANCELLED',
          cancelAtPeriodEnd: true,
        },
      });

      // Audit log
      await prisma.auditLog.create({
        data: {
          clinicId,
          action: 'CLINIC_CANCELLED',
          metadata: { reason },
        },
      });

      logger.info({ clinicId, jobId: job.id }, 'Release clinic job completed');
    } catch (error) {
      logger.error({ err: error, clinicId, jobId: job.id }, 'Release clinic job failed');
      throw error;
    }
  },
  {
    connection: redisConnection,
    concurrency: 1,
  }
);

releaseClinicWorker.on('completed', (job) => {
  logger.info({ jobId: job.id }, 'Release job completed');
});

releaseClinicWorker.on('failed', (job, err) => {
  logger.error({ err, jobId: job?.id }, 'Release job failed');
});

releaseClinicWorker.on('error', (err) => {
  logger.error({ err }, 'Release worker error');
});