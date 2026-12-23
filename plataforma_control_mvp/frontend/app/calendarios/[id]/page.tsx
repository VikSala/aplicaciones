'use client';
import Link from 'next/link';
import {useParams} from 'next/navigation';
import {CalendarWorkspace} from '@/components/CalendarWorkspace';
export default function DirectCalendar() {
  const params=useParams<{id:string}>();
  return <main className="calendar-direct"><header><Link href="/">← Volver a Plataforma de Control</Link><strong>Calendario de empresa</strong></header><div className="page-content"><CalendarWorkspace initialCalendarId={params.id}/></div></main>;
}
