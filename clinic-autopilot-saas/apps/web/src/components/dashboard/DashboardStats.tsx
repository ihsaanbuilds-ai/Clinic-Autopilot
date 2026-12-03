'use client';

import { Card, CardContent } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import {
  Calendar,
  Clock,
  Users,
  AlertTriangle,
  TrendingUp,
  TrendingDown,
} from 'lucide-react';

interface StatCardProps {
  title: string;
  value: number | string;
  icon: React.ReactNode;
  trend?: { value: number; label: string };
  color: 'primary' | 'success' | 'warning' | 'destructive' | 'info';
  href?: string;
}

const colorClasses = {
  primary: 'bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400',
  success: 'bg-green-50 text-green-600 dark:bg-green-900/30 dark:text-green-400',
  warning: 'bg-yellow-50 text-yellow-600 dark:bg-yellow-900/30 dark:text-yellow-400',
  destructive: 'bg-red-50 text-red-600 dark:bg-red-900/30 dark:text-red-400',
  info: 'bg-purple-50 text-purple-600 dark:bg-purple-900/30 dark:text-purple-400',
};

function StatCard({ title, value, icon, trend, color, href }: StatCardProps) {
  const IconComponent = icon as React.ElementType;

  return (
    <Card className="transition-shadow hover:shadow-md">
      <CardContent className="p-6">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-sm font-medium text-muted-foreground">{title}</p>
            <p className="mt-1 text-3xl font-bold tracking-tight">{value}</p>
            {trend && (
              <div className="mt-2 flex items-center gap-1 text-sm">
                {trend.value >= 0 ? (
                  <TrendingUp className="h-4 w-4 text-green-600" />
                ) : (
                  <TrendingDown className="h-4 w-4 text-red-600" />
                )}
                <span className={cn('font-medium', trend.value >= 0 ? 'text-green-600' : 'text-red-600')}>
                  {Math.abs(trend.value)}%
                </span>
                <span className="text-muted-foreground">{trend.label}</span>
              </div>
            )}
          </div>
          <div className={cn('p-3 rounded-xl', colorClasses[color])}>
            <IconComponent className="h-6 w-6" aria-hidden="true" />
          </div>
        </div>
        {href && (
          <a href={href} className="mt-4 inline-flex items-center gap-1 text-sm text-primary hover:underline">
            View details
            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
            </svg>
          </a>
        )}
      </CardContent>
    </Card>
  );
}

interface DashboardStatsProps {
  stats: {
    appointmentsToday: number;
    appointmentsThisWeek: number;
    waitlistCount: number;
    escalationsCount: number;
    totalPatients: number;
  };
  clinic: any;
}

export function DashboardStats({ stats, clinic }: DashboardStatsProps) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
      <StatCard
        title="Today's Appointments"
        value={stats.appointmentsToday}
        icon={<Calendar className="h-6 w-6" />}
        color="primary"
        href="/dashboard/schedule"
      />
      <StatCard
        title="This Week"
        value={stats.appointmentsThisWeek}
        icon={<Clock className="h-6 w-6" />}
        color="info"
        href="/dashboard/schedule?view=week"
      />
      <StatCard
        title="Waitlist"
        value={stats.waitlistCount}
        icon={<Users className="h-6 w-6" />}
        color="warning"
        href="/dashboard/waitlist"
      />
      <StatCard
        title="Escalations"
        value={stats.escalationsCount}
        icon={<AlertTriangle className="h-6 w-6" />}
        color={stats.escalationsCount > 0 ? 'destructive' : 'success'}
        href="/dashboard/escalations"
      />
      <StatCard
        title="Total Patients"
        value={stats.totalPatients}
        icon={<Users className="h-6 w-6" />}
        color="success"
        href="/dashboard/patients"
      />
    </div>
  );
}