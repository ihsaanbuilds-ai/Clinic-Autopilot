'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import {
  CalendarPlus,
  UserPlus,
  MessageSquare,
  Phone,
  Settings,
  BarChart3,
  CreditCard,
  Users,
  Stethoscope,
  ExternalLink,
  Wifi,
  WifiOff,
} from 'lucide-react';

interface QuickActionsProps {
  clinic: any;
  membership: any;
}

const actions = [
  {
    name: 'Book Appointment',
    description: 'Schedule a new appointment',
    icon: CalendarPlus,
    href: '/dashboard/schedule/new',
    color: 'bg-blue-100 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400',
  },
  {
    name: 'Add Patient',
    description: 'Register a new patient',
    icon: UserPlus,
    href: '/dashboard/patients/new',
    color: 'bg-green-100 text-green-600 dark:bg-green-900/30 dark:text-green-400',
  },
  {
    name: 'WhatsApp Dashboard',
    description: 'Manage WhatsApp conversations',
    icon: MessageSquare,
    href: '/dashboard/whatsapp',
    color: 'bg-green-100 text-green-600 dark:bg-green-900/30 dark:text-green-400',
    badge: clinic?.baileysSession?.status === 'CONNECTED' ? 'Connected' : 'Disconnected',
    badgeVariant: clinic?.baileysSession?.status === 'CONNECTED' ? 'success' : 'destructive',
  },
  {
    name: 'Voice Calls',
    description: 'View call logs & recordings',
    icon: Phone,
    href: '/dashboard/voice',
    color: 'bg-purple-100 text-purple-600 dark:bg-purple-900/30 dark:text-purple-400',
    badge: clinic?.exotelNumber?.status === 'ACTIVE' ? 'Active' : 'Not configured',
    badgeVariant: clinic?.exotelNumber?.status === 'ACTIVE' ? 'success' : 'outline',
  },
  {
    name: 'Manage Doctors',
    description: 'Add/edit doctors & schedules',
    icon: Stethoscope,
    href: '/dashboard/doctors',
    color: 'bg-indigo-100 text-indigo-600 dark:bg-indigo-900/30 dark:text-indigo-400',
  },
  {
    name: 'Analytics',
    description: 'View reports & insights',
    icon: BarChart3,
    href: '/dashboard/analytics',
    color: 'bg-orange-100 text-orange-600 dark:bg-orange-900/30 dark:text-orange-400',
  },
  {
    name: 'Billing & Subscription',
    description: 'Manage your plan & payments',
    icon: CreditCard,
    href: '/dashboard/billing',
    color: 'bg-pink-100 text-pink-600 dark:bg-pink-900/30 dark:text-pink-400',
    badge: clinic?.subscription?.plan || 'Trial',
    badgeVariant: 'info',
  },
  {
    name: 'Settings',
    description: 'Clinic configuration',
    icon: Settings,
    href: '/dashboard/settings',
    color: 'bg-gray-100 text-gray-600 dark:bg-gray-900/30 dark:text-gray-400',
  },
];

export function QuickActions({ clinic, membership }: QuickActionsProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center justify-between">
          Quick Actions
          <span className="text-sm font-normal text-muted-foreground">Common tasks</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        <div className="grid grid-cols-2 gap-3 p-4">
          {actions.map((action) => (
            <a
              key={action.name}
              href={action.href}
              className="flex flex-col items-center gap-2 p-4 rounded-lg border hover:bg-accent/50 transition-colors group"
            >
              <div className={cn('p-3 rounded-xl', action.color)}>
                <action.icon className="h-6 w-6" aria-hidden="true" />
              </div>
              <div className="text-center">
                <p className="font-medium text-sm">{action.name}</p>
                <p className="text-xs text-muted-foreground">{action.description}</p>
                {action.badge && (
                  <Badge variant={action.badgeVariant as any} className="mt-1">
                    {action.badge}
                  </Badge>
                )}
              </div>
            </a>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}