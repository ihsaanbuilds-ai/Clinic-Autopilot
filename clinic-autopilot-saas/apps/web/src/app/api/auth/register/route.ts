import { NextRequest, NextResponse } from 'next/server';
import { prisma } from '@/lib/prisma';
import bcrypt from 'bcryptjs';
import { z } from 'zod';
import { generateSlug } from '@/lib/utils';

const registerSchema = z.object({
  name: z.string().min(2),
  email: z.string().email(),
  password: z.string().min(8),
  clinicName: z.string().min(2),
  phone: z.string().min(10),
  plan: z.enum(['STARTER', 'GROWTH', 'PRO']),
});

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const validated = registerSchema.safeParse(body);

    if (!validated.success) {
      return NextResponse.json(
        { message: 'Invalid input', errors: validated.error.flatten().fieldErrors },
        { status: 400 }
      );
    }

    const { name, email, password, clinicName, phone, plan } = validated.data;

    // Check if user already exists
    const existingUser = await prisma.user.findUnique({ where: { email } });
    if (existingUser) {
      return NextResponse.json(
        { message: 'An account with this email already exists' },
        { status: 409 }
      );
    }

    // Hash password
    const passwordHash = await bcrypt.hash(password, 12);

    // Generate unique clinic slug
    const slug = generateSlug(clinicName);

    // Create user and clinic in a transaction
    const result = await prisma.$transaction(async (tx) => {
      // Create user
      const user = await tx.user.create({
        data: {
          email,
          passwordHash,
          name,
          role: 'CLINIC_OWNER',
        },
      });

      // Create clinic
      const clinic = await tx.clinic.create({
        data: {
          slug,
          name: clinicName,
          ownerEmail: email,
          status: 'TRIAL',
          trialEndsAt: new Date(Date.now() + 14 * 24 * 60 * 60 * 1000), // 14 days
        },
      });

      // Create clinic membership
      await tx.clinicMember.create({
        data: {
          clinicId: clinic.id,
          userId: user.id,
          role: 'CLINIC_OWNER',
        },
      });

      // Create clinic settings
      await tx.clinicSettings.create({
        data: {
          clinicId: clinic.id,
          clinicPhone: phone,
        },
      });

      // Create subscription (trial)
      const trialEndsAt = new Date(Date.now() + 14 * 24 * 60 * 60 * 1000);
      await tx.subscription.create({
        data: {
          clinicId: clinic.id,
          plan,
          status: 'TRIALING',
          currentPeriodStart: new Date(),
          currentPeriodEnd: trialEndsAt,
          trialEndsAt,
        },
      });

      // Create provisioning log
      await tx.provisioningLog.create({
        data: {
          clinicId: clinic.id,
          status: 'PENDING',
          steps: [
            { step: 'database_created', status: 'pending', timestamp: new Date().toISOString() },
            { step: 'exotel_provisioned', status: 'pending', timestamp: null },
            { step: 'baileys_started', status: 'pending', timestamp: null },
          ],
        },
      });

      // Create audit log
      await tx.auditLog.create({
        data: {
          clinicId: clinic.id,
          userId: user.id,
          action: 'CLINIC_CREATED',
          metadata: { plan, phone },
        },
      });

      return { user, clinic };
    });

    return NextResponse.json(
      {
        message: 'Account created successfully',
        clinic: { id: result.clinic.id, slug: result.clinic.slug },
      },
      { status: 201 }
    );
  } catch (error) {
    console.error('Registration error:', error);
    return NextResponse.json(
      { message: 'Internal server error' },
      { status: 500 }
    );
  }
}