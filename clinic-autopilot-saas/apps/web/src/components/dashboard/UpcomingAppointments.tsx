'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { formatDateTime, formatTime } from '@/lib/utils';
import { MoreHorizontal, Calendar, User, Stethoscope, Clock } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface Appointment {
  id: string;
  starts_at: string;
  status: string;
  patient_name: string;
  patient_phone: string;
  doctor_name: string;
}

interface UpcomingAppointmentsProps {
  appointments: Appointment[];
  clinicTimezone: string;
}

const statusStyles = {
  booked: 'bg-blue-100 text-blue-800',
  confirmed: 'bg-green-100 text-green-800',
  cancelled: 'bg-gray-100 text-gray-800',
  no_show: 'bg-red-100 text-red-800',
  completed: 'bg-purple-100 text-purple-800',
};

export function UpcomingAppointments({ appointments, clinicTimezone }: UpcomingAppointmentsProps) {
  if (appointments.length === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center justify-between">
            Upcoming Appointments
            <span className="text-sm font-normal text-muted-foreground">Next 5</span>
          </CardTitle>
        </CardHeader>
        <CardContent className="py-8 text-center">
          <Calendar className="h-12 w-12 mx-auto text-muted-foreground/50" />
          <p className="mt-4 text-muted-foreground">No upcoming appointments</p>
          <p className="text-sm text-muted-foreground">Appointments will appear here once booked</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center justify-between">
          Upcoming Appointments
          <span className="text-sm font-normal text-muted-foreground">Next 5</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        <div className="divide-y">
          {appointments.map((appt) => (
            <div
              key={appt.id}
              className="flex items-center gap-4 p-4 hover:bg-accent/50 transition-colors"
            >
              <div className="flex flex-col items-center gap-1 w-16 shrink-0">
                <span className="text-lg font-bold text-foreground">
                  {new Date(appt.starts_at).getDate()}
                </span>
                <span className="text-xs text-muted-foreground uppercase">
                  {new Date(appt.starts_at).toLocaleDateString('en-IN', { month: 'short' })}
                </span>
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-medium truncate">{appt.patient_name}</span>
                  <Badge variant="outline" className="text-xs">
                    {formatTime(appt.starts_at)}
                  </Badge>
                </div>
                <div className="flex items-center gap-3 mt-1 text-sm text-muted-foreground">
                  <span className="flex items-center gap-1">
                    <User className="h-3 w-3" />
                    {appt.patient_phone}
                  </span>
                  <span className="flex items-center gap-1">
                    <Stethoscope className="h-3 w-3" />
                    {appt.doctor_name}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Badge
                  className={cn('text-xs', statusStyles[appt.status as keyof typeof statusStyles] || 'bg-gray-100 text-gray-800')}
                >
                  {appt.status.replace('_', ' ')}
                </Badge>
                <Button variant="ghost" size="icon" className="h-8 w-8">
                  <MoreHorizontal className="h-4 w-4" />
                </Button>
              </div>
            </div>
          ))}
        </div>
        <div className="p-4 border-t">
          <Button variant="outline" className="w-full" asChild>
            <a href="/dashboard/schedule">View all appointments</a>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}