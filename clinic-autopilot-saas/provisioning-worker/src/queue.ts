import { Queue, Worker, Job } from 'bullmq';
import IORedis from 'ioredis';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

const REDIS_URL = process.env.REDIS_URL || 'redis://localhost:6379';

export const redisConnection = new IORedis(REDIS_URL, {
  maxRetriesPerRequest: null,
  retryStrategy: (times) => Math.min(times * 100, 3000),
});

redisConnection.on('error', (err) => {
  logger.error({ err }, 'Redis connection error');
});

redisConnection.on('connect', () => {
  logger.info('Redis connected');
});

// Queue names
export const QUEUES = {
  PROVISION_CLINIC: 'provision-clinic',
  PROVISION_EXOTEL: 'provision-exotel',
  START_BAILEYS: 'start-baileys',
  SEED_CLINIC_DATA: 'seed-clinic-data',
  RELEASE_CLINIC: 'release-clinic',
} as const;

// Create queues
export const provisionClinicQueue = new Queue(QUEUES.PROVISION_CLINIC, {
  connection: redisConnection,
  defaultJobOptions: {
    attempts: 3,
    backoff: { type: 'exponential', delay: 5000 },
    removeOnComplete: 100,
    removeOnFail: 50,
  },
});

export const releaseClinicQueue = new Queue(QUEUES.RELEASE_CLINIC, {
  connection: redisConnection,
});

// Job data types
export interface ProvisionClinicJobData {
  clinicId: string;
}

export interface ReleaseClinicJobData {
  clinicId: string;
  reason: string;
}

// Add jobs to queues
export async function queueProvisionClinic(clinicId: string): Promise<void> {
  await provisionClinicQueue.add('provision', { clinicId }, {
    jobId: `provision-${clinicId}`,
  });
  logger.info({ clinicId }, 'Provision clinic job queued');
}

export async function queueReleaseClinic(clinicId: string, reason: string): Promise<void> {
  await releaseClinicQueue.add('release', { clinicId, reason }, {
    jobId: `release-${clinicId}`,
  });
  logger.info({ clinicId, reason }, 'Release clinic job queued');
}

// Graceful shutdown
export async function closeQueues(): Promise<void> {
  await Promise.all([
    provisionClinicQueue.close(),
    releaseClinicQueue.close(),
    redisConnection.quit(),
  ]);
  logger.info('Queues closed');
}