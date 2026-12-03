'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { formatDateTime } from '@/lib/utils';
import {
  CalendarPlus,
  UserPlus,
  MessageSquare,
  Phone,
  AlertTriangle,
  Star,
  Clock,
} from 'lucide-react';
import { cn } from '@/lib/utils';

interface Activity {
  id: string;
  type: 'appointment_created' | 'appointment_cancelled' | 'waitlist_joined' | 'escalation_created' | 'review_received' | 'patient_created';
  title: string;
  description: string;
  timestamp: string;
  metadata?: Record<string, any>;
}

const activityIcons = {
  appointment_created: CalendarPlus,
  appointment_cancelled: Clock,
  waitlist_joined: UserPlus,
  escalation_created: AlertTriangle,
  review_received: Star,
  patient_created: UserPlus,
};

const activityColors = {
  appointment_created: 'bg-blue-100 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400',
  appointment_cancelled: 'bg-gray-100 text-gray-600 dark:bg-gray-900/30 dark:text-gray-400',
  waitlist_joined: 'bg-yellow-100 text-yellow-600 dark:bg-yellow-900/30 dark:text-yellow-400',
  escalation_created: 'bg-red-100 text-red-600 dark:bg-red-900/30 dark:text-red-400',
  review_received: 'bg-green-100 text-green-600 dark:bg-green-900/30 dark:text-green-400',
  patient_created: 'bg-purple-100 text-purple-600 dark:bg-purple-900/30 dark:text-purple-400',
};

interface RecentActivityProps {
  clinicId: string;
}

export function RecentActivity({ clinicId }: RecentActivityProps) {
  // In a real app, this would fetch from an activity log API
  // For now, showing mock data structure
  const mockActivities: Activity[] = [
    {
      id: '1',
      type: 'appointment_created',
      title: 'New appointment booked',
      description: 'Priya Sharma booked with Dr. Kurian for tomorrow at 10:00 AM',
      timestamp: new Date(Date.now() - 15 * 60 * 1000).toISOString(),
    },
    {
      id: '2',
      type: 'waitlist_joined',
      title: 'Patient joined waitlist',
      description: 'Rajesh Kumar added to waitlist for Dr. Patel on Friday',
      timestamp: new Date(Date.now() - 45 * 60 * 1000).toISOString(),
    },
    {
      id: '3',
      type: 'review_received',
      title: '5-star review received',
      description: 'Anita Desai left a 5-star Google review after her consultation',
      timestamp: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
    },
    {
      id: '4',
      type: 'escalation_created',
      title: 'Escalation created',
      description: 'Patient requested to speak with staff regarding billing question',
      timestamp: new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString(),
    },
    {
      id: '5',
      type: 'appointment_created',
      title: 'Appointment confirmed',
      description: 'Vikram Singh confirmed appointment for today at 2:30 PM',
      timestamp: new Date(Date.now() - 5 * 60 * 60 * 1000).toISOString(),
    },
  ];

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center justify-between">
          Recent Activity
          <span className="text-sm font-normal text-muted-foreground">Live updates</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        <div className="divide-y">
          {mockActivities.map((activity) => {
            const Icon = activityIcons[activity.type];
            return (
              <div
                key={activity.id}
                className="flex items-start gap-4 p-4 hover:bg-accent/50 transition-colors"
              >
                <div className={cn('flex h-10 w-10 items-center justify-center rounded-full shrink-0', activityColors[activity.type])}>
                  <Icon className="h-5 w-5" aria-hidden="true" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-medium">{activity.title}</p>
                  <p className="text-sm text-muted-foreground mt-0.5">{activity.description}</p>
                  <p className="text-xs text-muted-foreground mt-1">
                    {formatDateTime(activity.timestamp)}
                  </p>
                </div>
                <Badge variant="outline" className="text-xs mt-1">
                  {activity.type.replace('_', ' ')}
                </Badge>
              </div>
            );
          })}
        </div>
        <div className="p-4 border-t text-center">
          <a href="/dashboard/activity" className="text-sm text-primary hover:underline">
            View all activity
          </a>
        </div>
      </CardContent>
    </Card>
  );
}