import { auth } from '@/lib/auth';
import { prisma } from '@/lib/prisma';
import { DashboardStats } from '@/components/dashboard/DashboardStats';
import { RecentActivity } from '@/components/dashboard/RecentActivity';
import { QuickActions } from '@/components/dashboard/QuickActions';
import { UpcomingAppointments } from '@/components/dashboard/UpcomingAppointments';

export default async function DashboardPage() {
  const session = await auth();

  if (!session?.user) {
    return null;
  }

  // Get user's clinic
  const membership = await prisma.clinicMember.findFirst({
    where: { userId: session.user.id },
    include: {
      clinic: {
        include: {
          subscription: true,
          settings: true,
          exotelNumber: true,
          baileysSession: true,
        },
      },
    },
  });

  if (!membership) {
    return (
      <div className="p-8 text-center">
        <h1 className="text-2xl font-bold mb-4">No clinic found</h1>
        <p className="text-muted-foreground">Contact support to set up your clinic.</p>
      </div>
    );
  }

  const clinic = membership.clinic;

  // Get stats
  const [
    appointmentsToday,
    appointmentsThisWeek,
    waitlistCount,
    escalationsCount,
    totalPatients,
    recentAppointments,
  ] = await Promise.all([
    prisma.$queryRaw`
      SELECT COUNT(*)::int as count FROM appointments 
      WHERE clinic_id = ${clinic.id} 
      AND DATE(starts_at AT TIME ZONE ${clinic.timezone}) = CURRENT_DATE
      AND status IN ('booked', 'confirmed')
    `,
    prisma.$queryRaw`
      SELECT COUNT(*)::int as count FROM appointments 
      WHERE clinic_id = ${clinic.id} 
      AND starts_at >= NOW() 
      AND starts_at < NOW() + INTERVAL '7 days'
      AND status IN ('booked', 'confirmed')
    `,
    prisma.$queryRaw`
      SELECT COUNT(*)::int as count FROM waitlist_entries 
      WHERE clinic_id = ${clinic.id} 
      AND status = 'waiting'
    `,
    prisma.$queryRaw`
      SELECT COUNT(*)::int as count FROM escalations 
      WHERE clinic_id = ${clinic.id} 
      AND status = 'open'
    `,
    prisma.$queryRaw`
      SELECT COUNT(*)::int as count FROM patients 
      WHERE clinic_id = ${clinic.id}
    `,
    prisma.$queryRaw`
      SELECT a.*, p.name as patient_name, p.phone as patient_phone, d.name as doctor_name
      FROM appointments a
      JOIN patients p ON a.patient_id = p.id
      JOIN doctors d ON a.doctor_id = d.id
      WHERE a.clinic_id = ${clinic.id}
      AND a.starts_at >= NOW()
      AND a.status IN ('booked', 'confirmed')
      ORDER BY a.starts_at ASC
      LIMIT 5
    `,
  ]);

  const stats = {
    appointmentsToday: appointmentsToday[0]?.count || 0,
    appointmentsThisWeek: appointmentsThisWeek[0]?.count || 0,
    waitlistCount: waitlistCount[0]?.count || 0,
    escalationsCount: escalationsCount[0]?.count || 0,
    totalPatients: totalPatients[0]?.count || 0,
  };

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold">Dashboard</h1>
          <p className="text-muted-foreground">
            Welcome back, {session.user.name || 'Doctor'}! Here&apos;s what&apos;s happening at {clinic.name}.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className={`px-2 py-1 rounded-full text-xs font-medium ${
            clinic.status === 'ACTIVE' ? 'bg-green-100 text-green-800' :
            clinic.status === 'TRIAL' ? 'bg-blue-100 text-blue-800' :
            'bg-gray-100 text-gray-800'
          }`}>
            {clinic.status}
          </span>
          {clinic.trialEndsAt && clinic.status === 'TRIAL' && (
            <span className="text-sm text-muted-foreground">
              Trial ends {new Date(clinic.trialEndsAt).toLocaleDateString()}
            </span>
          )}
        </div>
      </div>

      {/* Stats Grid */}
      <DashboardStats stats={stats} clinic={clinic} />

      {/* Main Content */}
      <div className="grid gap-6 lg:grid-cols-7">
        <div className="lg:col-span-4 space-y-6">
          <UpcomingAppointments appointments={recentAppointments as any[]} clinicTimezone={clinic.timezone} />
          <RecentActivity clinicId={clinic.id} />
        </div>
        <div className="lg:col-span-3 space-y-6">
          <QuickActions clinic={clinic} membership={membership} />
        </div>
      </div>
    </div>
  );
}