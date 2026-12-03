import axios from 'axios';
import { prisma } from '../lib/prisma';
import pino from 'pino';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

const EXOTEL_BASE_URL = process.env.EXOTEL_BASE_URL || 'https://api.exotel.com/v1/Accounts';
const EXOTEL_SID = process.env.EXOTEL_ACCOUNT_SID;
const EXOTEL_API_KEY = process.env.EXOTEL_API_KEY;
const EXOTEL_API_TOKEN = process.env.EXOTEL_API_TOKEN;

interface ExotelNumberResponse {
  PhoneNumber: {
    Sid: string;
    PhoneNumber: string;
    FriendlyName: string;
    Status: string;
    MonthlyRental: string;
    DateCreated: string;
  };
}

export async function provisionExotel(clinic: {
  id: string;
  slug: string;
  name: string;
  settings: { clinicPhone?: string } | null;
}): Promise<void> {
  if (!EXOTEL_SID || !EXOTEL_API_KEY || !EXOTEL_API_TOKEN) {
    logger.warn({ clinicId: clinic.id }, 'Exotel credentials not configured, skipping');
    return;
  }

  const friendlyName = `Clinic Autopilot - ${clinic.name}`;
  const webhookUrl = `${process.env.NEXT_PUBLIC_API_URL || 'https://api.clinic-autopilot.ai'}/api/voice/${clinic.id}/process-call`;

  logger.info({ clinicId: clinic.id, friendlyName }, 'Provisioning Exotel number');

  try {
    // Provision a new virtual number from Exotel
    const response = await axios.post<ExotelNumberResponse>(
      `${EXOTEL_BASE_URL}/${EXOTEL_SID}/PhoneNumbers`,
      new URLSearchParams({
        PhoneNumberType: 'virtual',
        FriendlyName: friendlyName,
        VoiceCallbackUrl: webhookUrl,
        VoiceCallbackMethod: 'POST',
        SmsCallbackUrl: '', // Not used for WhatsApp
      }),
      {
        auth: {
          username: EXOTEL_API_KEY,
          password: EXOTEL_API_TOKEN,
        },
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
        },
      }
    );

    const number = response.data.PhoneNumber;
    const monthlyRentalPaise = Math.round(parseFloat(number.MonthlyRental) * 100);

    // Save to database
    await prisma.exotelNumber.upsert({
      where: { clinicId: clinic.id },
      create: {
        clinicId: clinic.id,
        exotelSid: number.Sid,
        phoneNumber: number.PhoneNumber,
        status: 'ACTIVE',
        monthlyRentalPaise,
        provisionedAt: new Date(),
      },
      update: {
        exotelSid: number.Sid,
        phoneNumber: number.PhoneNumber,
        status: 'ACTIVE',
        monthlyRentalPaise,
        provisionedAt: new Date(),
      },
    });

    // Update clinic settings with voice number
    await prisma.clinicSettings.upsert({
      where: { clinicId: clinic.id },
      create: {
        clinicId: clinic.id,
        voiceNumber: number.PhoneNumber,
      },
      update: {
        voiceNumber: number.PhoneNumber,
      },
    });

    logger.info({ clinicId: clinic.id, phoneNumber: number.PhoneNumber }, 'Exotel number provisioned');
  } catch (error) {
    if (axios.isAxiosError(error)) {
      logger.error({ err: error.response?.data, clinicId: clinic.id }, 'Exotel provisioning failed');
      throw new Error(`Exotel API error: ${error.response?.data?.message || error.message}`);
    }
    throw error;
  }
}

export async function releaseExotelNumber(clinicId: string): Promise<void> {
  if (!EXOTEL_SID || !EXOTEL_API_KEY || !EXOTEL_API_TOKEN) {
    return;
  }

  const exotelNumber = await prisma.exotelNumber.findUnique({ where: { clinicId } });
  if (!exotelNumber) return;

  try {
    await axios.delete(
      `${EXOTEL_BASE_URL}/${EXOTEL_SID}/PhoneNumbers/${exotelNumber.exotelSid}`,
      {
        auth: {
          username: EXOTEL_API_KEY,
          password: EXOTEL_API_TOKEN,
        },
      }
    );

    await prisma.exotelNumber.update({
      where: { clinicId },
      data: {
        status: 'RELEASED',
        releasedAt: new Date(),
      },
    });

    logger.info({ clinicId }, 'Exotel number released');
  } catch (error) {
    logger.error({ err: error, clinicId }, 'Failed to release Exotel number');
  }
}

export async function getExotelCallLogs(clinicId: string, fromDate: Date, toDate: Date): Promise<any[]> {
  if (!EXOTEL_SID || !EXOTEL_API_KEY || !EXOTEL_API_TOKEN) {
    return [];
  }

  const exotelNumber = await prisma.exotelNumber.findUnique({ where: { clinicId } });
  if (!exotelNumber) return [];

  try {
    const response = await axios.get(
      `${EXOTEL_BASE_URL}/${EXOTEL_SID}/Calls`,
      {
        auth: {
          username: EXOTEL_API_KEY,
          password: EXOTEL_API_TOKEN,
        },
        params: {
          From: fromDate.toISOString().split('T')[0],
          To: toDate.toISOString().split('T')[0],
          PhoneNumber: exotelNumber.phoneNumber,
        },
      }
    );

    return response.data.Calls?.Call || [];
  } catch (error) {
    logger.error({ err: error, clinicId }, 'Failed to fetch Exotel call logs');
    return [];
  }
}