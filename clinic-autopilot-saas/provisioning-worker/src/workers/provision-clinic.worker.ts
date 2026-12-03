import { Worker, Job } from 'bullmq';
import pino from 'pino';
import { redisConnection, QUEUES } from '../queue';
import { provisionClinic } from '../tasks/provision-clinic';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

export const provisionClinicWorker = new Worker<{ clinicId: string }>(
  QUEUES.PROVISION_CLINIC,
  async (job: Job<{ clinicId: string }>) => {
    const { clinicId } = job.data;
    logger.info({ clinicId, jobId: job.id }, 'Processing provision clinic job');

    try {
      await provisionClinic({ clinicId });
      logger.info({ clinicId, jobId: job.id }, 'Provision clinic job completed');
    } catch (error) {
      logger.error({ err: error, clinicId, jobId: job.id }, 'Provision clinic job failed');
      throw error;
    }
  },
  {
    connection: redisConnection,
    concurrency: 2,
    limiter: {
      max: 5,
      duration: 60000,
    },
  }
);

provisionClinicWorker.on('completed', (job) => {
  logger.info({ jobId: job.id, clinicId: job.data.clinicId }, 'Provision job completed');
});

provisionClinicWorker.on('failed', (job, err) => {
  logger.error({ err, jobId: job?.id, clinicId: job?.data?.clinicId }, 'Provision job failed');
});

provisionClinicWorker.on('error', (err) => {
  logger.error({ err }, 'Provision worker error');
});