'use client';
import {FormEvent, useCallback, useEffect, useMemo, useState} from 'react';
import {CalendarDays, CalendarPlus, ChevronLeft, ChevronRight, Clock3, Copy, Database, Link2, Pencil, Plus, Save, Trash2, UserRoundPlus, X} from 'lucide-react';
import {api} from '@/lib/api';
import CalendarMobileTools from '@/components/CalendarMobileTools';
import CalendarIntegrations from '@/components/CalendarIntegrations';

type Workspace = {id: string; name: string; role: 'owner' | 'editor' | 'viewer'};
type Calendar = {id: string; workspace_id: string; name: string; color: string; timezone: string; url: string};
type Event = {id: string; calendar_id: string; title: string; description: string; location: string; kind: 'appointment' | 'meeting' | 'reminder' | 'task'; status: string; start_at: string; end_at: string; blocks_availability: boolean; reminder_minutes: number | null; series_id: string | null; resource_id: string | null};
type Resource = {id:string; workspace_id:string; name:string; timezone:string; weekly_hours:Record<string,[string,string]>};
type Member = {id: string; username: string; role: string};
type OdooLink = {id: string; alias: string};
type Reminder = {event_id: string; calendar_id: string; title: string; start_at: string; due_at: string};
type View = 'month' | 'week' | 'day' | 'agenda';
type EventForm = {title: string; description: string; location: string; kind: Event['kind']; status: string; start: string; end: string; blocks_availability: boolean; reminder_minutes: string; repeat: 'none' | 'daily' | 'weekly'; until: string; resource_id:string};
const pad = (n: number) => String(n).padStart(2,'0');
const dayKey = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}`;
const localInput = (date: Date) => `${dayKey(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
const todayAt = () => {const d = new Date(); d.setHours(0,0,0,0); return d;};
const addDays = (d: Date, n: number) => {const out = new Date(d); out.setDate(out.getDate()+n); return out;};
const startWeek = (d: Date) => addDays(d, -((d.getDay()+6)%7));
const weekDays = ['L','M','X','J','V','S','D'];
const kindNames: Record<Event['kind'], string> = {appointment:'Cita',meeting:'Reunión',reminder:'Recordatorio',task:'Tarea'};
function blankEvent(date: Date): EventForm {
  const start = new Date(date); start.setHours(9,0,0,0);
  const end = new Date(start); end.setHours(10,0,0,0);
  return {title:'',description:'',location:'',kind:'appointment',status:'confirmed',start:localInput(start),end:localInput(end),blocks_availability:true,reminder_minutes:'',repeat:'none',until:'',resource_id:''};
}
function formatTime(s: string) {return new Intl.DateTimeFormat('es-ES',{hour:'2-digit',minute:'2-digit'}).format(new Date(s));}

export function CalendarWorkspace({initialCalendarId}: {initialCalendarId?: string}) {
  const [workspaces,setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId,setWorkspaceId] = useState('');
  const [calendars,setCalendars] = useState<Calendar[]>([]);
  const [calendarId,setCalendarId] = useState('all');
  const [events,setEvents] = useState<Event[]>([]);
  const [resources,setResources] = useState<Resource[]>([]);
  const [showResources,setShowResources]=useState(false);
  const [newResourceName,setNewResourceName]=useState('');
  const [editingResourceId,setEditingResourceId]=useState('');
  const [resourceTimezone,setResourceTimezone]=useState('Europe/Madrid');
  const [workingHours,setWorkingHours]=useState<Record<string,[string,string]>>(() => Object.fromEntries(Array.from({length:5},(_,i)=>[String(i),['09:00','18:00']])));
  const [editScope,setEditScope]=useState<'single'|'following'|'all'>('single');
  const [reminders,setReminders] = useState<Reminder[]>([]);
  const [cursor,setCursor] = useState(todayAt);
  const [view,setView] = useState<View>('month');
  const [error,setError] = useState('');
  const [loading,setLoading] = useState(false);
  const [editor,setEditor] = useState(false);
  const [editing,setEditing] = useState<Event|null>(null);
  const [eventForm,setEventForm] = useState<EventForm>(() => blankEvent(new Date()));
  const [targetCalendar,setTargetCalendar] = useState('');
  const [createWorkspace,setCreateWorkspace] = useState(false);
  const [createCalendar,setCreateCalendar] = useState(false);
  const [editingCalendarId,setEditingCalendarId] = useState('');
  const [companyName,setCompanyName] = useState('');
  const [calendarName,setCalendarName] = useState('');
  const [members,setMembers] = useState<Member[]>([]);
  const [showMembers,setShowMembers] = useState(false);
  const [showLinks,setShowLinks] = useState(false);
  const [showIntegrations,setShowIntegrations] = useState(false);
  const [availableLinks,setAvailableLinks] = useState<OdooLink[]>([]);
  const [linkedSources,setLinkedSources] = useState<OdooLink[]>([]);
  const [connectionToLink,setConnectionToLink] = useState('');
  const [memberUsername,setMemberUsername] = useState('');
  const [memberRole,setMemberRole] = useState<'viewer'|'editor'>('viewer');
  const [busy,setBusy] = useState(false);
  const workspace = workspaces.find(w=>w.id===workspaceId);
  const canEdit = workspace?.role === 'owner' || workspace?.role === 'editor';
  const canManage = workspace?.role === 'owner';

  const loadReminders=useCallback(async()=>{
    try{const data=await api<{items:Reminder[]}>('/calendar-reminders');setReminders(data.items);}catch{ /* Session errors are handled by the calendar requests. */ }
  },[]);
  useEffect(()=>{void loadReminders();const timer=setInterval(()=>void loadReminders(),60000);return()=>clearInterval(timer);},[loadReminders]);
  const loadWorkspaces = useCallback(async () => {
    const items = await api<Workspace[]>('/workspaces');
    setWorkspaces(items);
    setWorkspaceId(prev=>prev==='all'||items.some(w=>w.id===prev) ? prev : (items.length?'all':''));
  },[]);
  useEffect(()=>{void loadWorkspaces().catch(e=>setError(e.message));},[loadWorkspaces]);
  useEffect(()=>{
    if(!initialCalendarId) return;
    api<Calendar>(`/calendars/${encodeURIComponent(initialCalendarId)}`)
      .then(c=>{setWorkspaceId(c.workspace_id);setCalendarId(c.id);})
      .catch(e=>setError((e as Error).message));
  },[initialCalendarId]);
  useEffect(()=>{
    if (!workspaceId) {setCalendars([]);setEvents([]);return;}
    let active=true;
    const request=workspaceId==='all'
      ? Promise.all(workspaces.map(w=>api<Calendar[]>(`/workspaces/${w.id}/calendars`))).then(groups=>groups.flat())
      : api<Calendar[]>(`/workspaces/${workspaceId}/calendars`);
    request.then(items=>{
      if(!active)return;
      setCalendars(items);
      setCalendarId(prev=>items.some(c=>c.id===prev) ? prev : (initialCalendarId && items.some(c=>c.id===initialCalendarId) ? initialCalendarId : 'all'));
      setTargetCalendar(items[0]?.id || '');
    }).catch(e=>active&&setError(e.message));
    return ()=>{active=false;};
  },[workspaceId,initialCalendarId,workspaces]);

  useEffect(()=>{
    if(!workspaceId || workspaceId==='all'){setResources([]);return;}
    let active=true;
    api<Resource[]>(`/workspaces/${workspaceId}/resources`).then(data=>{if(active)setResources(data);}).catch(e=>{if(active)setError((e as Error).message);});
    return()=>{active=false;};
  },[workspaceId]);
  async function saveResource(e:FormEvent){
    e.preventDefault();setBusy(true);setError('');
    try{
      await api(`/workspaces/${workspaceId}/resources${editingResourceId?'/'+editingResourceId:''}`,{method:editingResourceId?'PATCH':'POST',body:JSON.stringify({name:newResourceName,timezone:resourceTimezone,weekly_hours:workingHours})});
      setResources(await api<Resource[]>(`/workspaces/${workspaceId}/resources`));setNewResourceName('');setEditingResourceId('');setShowResources(false);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const range = useMemo(()=>{
    const start=new Date(cursor); start.setHours(0,0,0,0);
    if(view==='month') {start.setDate(1); start.setDate(start.getDate() - ((start.getDay()+6)%7));}
    if(view==='week') start.setDate(start.getDate()-((start.getDay()+6)%7));
    const end=new Date(start);
    if(view==='month') end.setDate(end.getDate()+42);
    else if(view==='week') end.setDate(end.getDate()+7);
    else if(view==='agenda') {end.setDate(end.getDate()+30);}
    else end.setDate(end.getDate()+1);
    return {start,end};
  },[cursor,view]);
  const reloadEvents=useCallback(async()=>{
    const selected=calendarId==='all'?calendars:calendars.filter(c=>c.id===calendarId);
    if(!selected.length){setEvents([]);return;}
    setLoading(true);
    try {
      const args=new URLSearchParams({start:range.start.toISOString(),end:range.end.toISOString()});
      const results=await Promise.all(selected.map(c=>api<Event[]>(`/calendars/${c.id}/events?${args}`)));
      setEvents(results.flat().sort((a,b)=>new Date(a.start_at).getTime()-new Date(b.start_at).getTime()));
      setError('');
    } catch(e) {setError((e as Error).message);} finally {setLoading(false);}
  },[calendarId,calendars,range]);
  useEffect(()=>{void reloadEvents();},[reloadEvents]);
  const visibleEvents = useMemo(() => {
    const cutoff = todayAt().getTime();
    return events.filter(e => new Date(e.end_at).getTime() >= cutoff);
  }, [events]);
  const eventsOnDay=(day:Date)=>visibleEvents.filter(e=>{
    const start = new Date(e.start_at),end=new Date(e.end_at);
    const next=addDays(day,1);
    return start < next && end > day;
  });
  const calFor=(id:string)=>calendars.find(c=>c.id===id);
  const openEditor=(date: Date, event?: Event, selectedTime=false)=>{
    setEditing(event||null);setEditScope('single');
    setTargetCalendar(event?.calendar_id|| (calendarId==='all' ? calendars[0]?.id : calendarId) || '');
    if(event){setEventForm({title:event.title,description:event.description,location:event.location,kind:event.kind,status:event.status,start:localInput(new Date(event.start_at)),end:localInput(new Date(event.end_at)),blocks_availability:event.blocks_availability,reminder_minutes:event.reminder_minutes===null?'':String(event.reminder_minutes),repeat:'none',until:'',resource_id:event.resource_id||''});}
    else { const blank=blankEvent(date);if(selectedTime){const start=new Date(date),end=new Date(start.getTime()+60*60*1000);blank.start=localInput(start);blank.end=localInput(end);}setEventForm(blank);}
    setEditor(true);
  };
  async function saveEvent(e:FormEvent){
    e.preventDefault();setBusy(true);setError('');
    try {
      const payload: Record<string,unknown>={title:eventForm.title.trim(),description:eventForm.description,location:eventForm.location,kind:eventForm.kind,status:eventForm.status,start_at:new Date(eventForm.start).toISOString(),end_at:new Date(eventForm.end).toISOString(),blocks_availability:eventForm.blocks_availability,reminder_minutes:eventForm.reminder_minutes===''?null:Number(eventForm.reminder_minutes),resource_id:eventForm.resource_id||null};
      if(!editing){payload.repeat=eventForm.repeat;if(eventForm.repeat!=='none')payload.until=new Date(`${eventForm.until}T23:59:59`).toISOString();}
      await api(`/calendars/${targetCalendar}/events${editing?'/'+editing.id+'?scope='+editScope:''}`,{method:editing?'PATCH':'POST',body:JSON.stringify(payload)});
      setEditor(false);await Promise.all([reloadEvents(),loadReminders()]);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function deleteEvent(){
    if(!editing||!window.confirm('¿Eliminar este evento?'))return;
    setBusy(true);try{await api(`/calendars/${editing.calendar_id}/events/${editing.id}?scope=${editScope}`,{method:'DELETE'});setEditor(false);await Promise.all([reloadEvents(),loadReminders()]);}catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function saveWorkspace(e:FormEvent){e.preventDefault();setBusy(true);try{const ws=await api<Workspace>('/workspaces',{method:'POST',body:JSON.stringify({name:companyName})});await loadWorkspaces();setWorkspaceId(ws.id);setCreateWorkspace(false);setCompanyName('');setError('');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  async function saveCalendar(e:FormEvent){e.preventDefault();setBusy(true);try{
      if(editingCalendarId){
        const current = calendars.find(c=>c.id===editingCalendarId);
        await api(`/calendars/${editingCalendarId}`,{method:'PATCH',body:JSON.stringify({name:calendarName, color: current?.color || '#2563eb', timezone: current?.timezone || 'Europe/Madrid'})});
      }else{
        await api(`/workspaces/${workspaceId}/calendars`,{method:'POST',body:JSON.stringify({name:calendarName})});
      }
      const list=await api<Calendar[]>(`/workspaces/${workspaceId}/calendars`);
      setCalendars(list);
      if(editingCalendarId){
        const updated=list.find(c=>c.id===editingCalendarId);
        if(updated) setCalendarId(updated.id);
      }
      setCreateCalendar(false);setEditingCalendarId('');setCalendarName('');setError('');
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  function openCalendarEditor(){
    const current = calendars.find(c=>c.id===calendarId);
    if(!current) return;
    setEditingCalendarId(current.id);
    setCalendarName(current.name);
    setCreateCalendar(true);
  }
  async function loadMembers(){try{setMembers(await api<Member[]>(`/workspaces/${workspaceId}/members`));setShowMembers(true);}catch(e){setError((e as Error).message);}}
  async function loadLinkedSources(){
    try {
      const [available,assigned]=await Promise.all([
        api<OdooLink[]>('/odoo-connections'),
        api<OdooLink[]>(`/workspaces/${workspaceId}/odoo-connections`),
      ]);
      setAvailableLinks(available);setLinkedSources(assigned);setConnectionToLink('');setShowLinks(true);
    }catch(e){setError((e as Error).message);}
  }
  async function attachLink(e:FormEvent){
    e.preventDefault();if(!connectionToLink)return;
    setBusy(true);
    try{await api(`/workspaces/${workspaceId}/odoo-connections/${connectionToLink}`,{method:'POST'});await loadLinkedSources();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function unlink(id:string){
    setBusy(true);
    try{await api(`/workspaces/${workspaceId}/odoo-connections/${id}`,{method:'DELETE'});await loadLinkedSources();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function shareWorkspace(e:FormEvent){e.preventDefault();setBusy(true);try{await api(`/workspaces/${workspaceId}/members`,{method:'POST',body:JSON.stringify({username:memberUsername,role:memberRole})});setMemberUsername('');await loadMembers();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  const go=(delta:number)=>{const d=new Date(cursor);if(view==='month')d.setMonth(d.getMonth()+delta);else d.setDate(d.getDate()+delta*(view==='week'?7:view==='agenda'?30:1));setCursor(d);};
  const dateLabel=new Intl.DateTimeFormat('es-ES',{month:'long',year:'numeric', ...(view==='day'?{day:'numeric' as const}:{})}).format(cursor);
  async function moveEventToSlot(eventId:string, when:Date){
    const original=events.find(e=>e.id===eventId);
    if(!original||!canEdit)return;
    const duration=new Date(original.end_at).getTime()-new Date(original.start_at).getTime();
    try{setBusy(true);setError('');await api(`/calendars/${original.calendar_id}/events/${original.id}`,{method:'PATCH',body:JSON.stringify({start_at:when.toISOString(),end_at:new Date(when.getTime()+duration).toISOString()})});await reloadEvents();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const renderEvent=(e:Event)=> <button draggable={!!canEdit} onDragStart={evt=>evt.dataTransfer.setData("text/calendar-event",e.id)} className="cal-event" style={{'--event-color':calFor(e.calendar_id)?.color||'#2563eb'} as React.CSSProperties} key={e.id} onClick={evt=>{evt.stopPropagation();openEditor(new Date(e.start_at),e);}} title={`${formatTime(e.start_at)} ${e.title}`}>
    <span className="cal-event-time">{formatTime(e.start_at)}</span> {e.title}{e.status==='cancelled'?' · Cancelado':''}
  </button>;
  return <section className="calendar-section">
    <div className="page-head calendar-head"><div><div className="eyebrow navy">ORGANIZACIÓN · CALENDARIOS AVANZADOS</div><h1>Calendarios<span className="period">.</span></h1><p>Agendas propias de la plataforma, sin depender de Odoo.</p></div>
      <div className="calendar-head-actions"><CalendarMobileTools/><button className="button secondary" onClick={()=>setCreateWorkspace(true)}><Plus size={16}/> Empresa</button>{canEdit&&<button className="button primary" disabled={!calendars.length} onClick={()=>openEditor(new Date())}><CalendarPlus size={16}/> Nueva cita</button>}</div></div>
    {error&&<div className="cal-error" role="alert">{error} <button onClick={()=>setError('')} aria-label="Cerrar"><X size={14}/></button></div>}
    {error.includes('Inicia sesión')&&<p><a href="/">Accede a tu cuenta para consultar este calendario.</a></p>}
    {!workspaces.length && <div className="empty-state"><CalendarDays size={36}/><h3>Organiza tu primera empresa</h3><p>Cada empresa puede tener varios calendarios propios, independientes de Odoo.</p><button className="button primary" onClick={()=>setCreateWorkspace(true)}>Crear primera empresa</button></div>}
    {!!workspaces.length&&<>
      <div className="cal-toolbar"><label>Empresa <select name="calendar-workspace" value={workspaceId} onChange={e=>{setCalendarId('all');setWorkspaceId(e.target.value);}}><option value="all">Todas mis empresas</option>{workspaces.map(w=><option value={w.id} key={w.id}>{w.name}</option>)}</select></label>
        <label>Calendario <select name="calendar-filter" value={calendarId} onChange={e=>setCalendarId(e.target.value)}><option value="all">Todos los calendarios</option>{calendars.map(c=><option value={c.id} key={c.id}>{c.name}</option>)}</select></label>
        {canEdit&&<button className="button secondary" onClick={()=>{setEditingCalendarId('');setCalendarName('');setCreateCalendar(true);}}><Plus size={15}/> Calendario</button>}
        {canEdit&&workspaceId!=='all'&&calendarId!=='all'&&<button className="button secondary" onClick={openCalendarEditor}><Pencil size={15}/> Renombrar</button>}
        {canEdit&&<button className="button secondary" onClick={()=>setShowResources(true)}><UserRoundPlus size={15}/> Personas y recursos</button>}
        {canManage&&<button className="button secondary" onClick={()=>void loadMembers()}><UserRoundPlus size={15}/> Accesos</button>}
        {canManage&&<button className="button secondary" onClick={()=>void loadLinkedSources()}><Database size={15}/> Asociar Odoo</button>}
        {canManage&&<button className="button secondary" onClick={()=>setShowIntegrations(true)}><Link2 size={15}/> Integraciones e IA</button>}
      </div>
      {workspaceId==='all'&&<p className="form-note">Vista conjunta de empresas. Selecciona una empresa para crear o modificar eventos.</p>}
      {reminders.filter(r=>calendars.some(c=>c.id===r.calendar_id)&&(calendarId==='all'||r.calendar_id===calendarId)).length>0&&<div className="cal-reminder-panel"><div className="cal-reminder-heading"><Clock3 size={17}/><b>Próximos recordatorios</b><span>En la plataforma; avisos externos según preferencias</span></div>
        {reminders.filter(r=>calendars.some(c=>c.id===r.calendar_id)&&(calendarId==='all'||r.calendar_id===calendarId)).slice(0,5).map(r=><div key={r.event_id} className="cal-reminder-line"><span>{r.title}</span><small>{new Intl.DateTimeFormat('es-ES',{dateStyle:'short',timeStyle:'short'}).format(new Date(r.start_at))}</small></div>)}
      </div>}
      <div className="cal-navigation"><div className="cal-period-nav"><button aria-label="Anterior" onClick={()=>go(-1)}><ChevronLeft size={20}/></button><button onClick={()=>setCursor(todayAt())}>Hoy</button><button aria-label="Siguiente" onClick={()=>go(1)}><ChevronRight size={20}/></button><strong>{dateLabel}</strong></div>
        <div className="cal-view-toggle">{(['month','week','day','agenda'] as View[]).map(v=><button key={v} className={view===v?'active':''} onClick={()=>setView(v)}>{({month:'Mes',week:'Semana',day:'Día',agenda:'Agenda'} as Record<View,string>)[v]}</button>)}</div></div>
      {loading&&<span className="cal-loading">Actualizando eventos…</span>}
      {view==='month'&&<div className="cal-month"><div className="cal-weekdays">{weekDays.map((x,i)=><b key={i}>{x}</b>)}</div><div className="cal-days">{Array.from({length:42},(_,i)=>{const day=addDays(range.start,i),today=dayKey(day)===dayKey(new Date()),inMonth=day.getMonth()===cursor.getMonth();return <div key={i} className={`cal-day ${!inMonth?'outside':''} ${today?'today':''}`} onClick={()=>{setCursor(day);setView('day');}}><span>{day.getDate()}</span><div className="cal-day-events">{eventsOnDay(day).slice(0,3).map(renderEvent)}{eventsOnDay(day).length>3&&<small>+{eventsOnDay(day).length-3} más</small>}</div></div>;})}</div></div>}
      {(view==='week'||view==='day')&&<div className="cal-week-grid cal-slot-grid" style={{gridTemplateColumns:`repeat(${view==='day'?1:7},minmax(${view==='day'?260:130}px,1fr))`}}>
        {Array.from({length:view==='day'?1:7},(_,i)=>{const day=addDays(range.start,i);return <div className="cal-week-column" key={i}>
          <button className="cal-week-date" onClick={()=>{setCursor(day);setView('day');}}>{new Intl.DateTimeFormat('es-ES',{weekday:'short',day:'numeric',month:'short'}).format(day)}</button>
          {Array.from({length:24},(_,slot)=>{const d=new Date(day);d.setHours(8+Math.floor(slot/2),slot%2?30:0,0,0);return <button key={slot} type="button" className="cal-time-slot" onDragOver={e=>{if(canEdit)e.preventDefault();}} onDrop={e=>{e.preventDefault();const id=e.dataTransfer.getData("text/calendar-event");if(id)void moveEventToSlot(id,d);}} disabled={!canEdit} title={`Nueva cita a las ${pad(d.getHours())}:${pad(d.getMinutes())}`} onClick={()=>openEditor(d,undefined,true)}><span>{pad(d.getHours())}:{pad(d.getMinutes())}</span><Plus size={13}/></button>;})}
          <div className="cal-slot-events">{eventsOnDay(day).map(renderEvent)}</div>
        </div>;})}
      </div>}
      {view==='agenda'&&<div className="cal-agenda">{Array.from({length:30},(_,i)=>{const day=addDays(range.start,i),dayEvents=eventsOnDay(day);return <div key={i} className="cal-agenda-day"><div className="cal-agenda-title"><strong>{new Intl.DateTimeFormat('es-ES',{weekday:'long',day:'numeric',month:'long'}).format(day)}</strong>{canEdit&&<button onClick={()=>openEditor(day)}><Plus size={15}/> Añadir</button>}</div>{dayEvents.length?dayEvents.map(e=><div className="cal-agenda-row" key={e.id}><span>{formatTime(e.start_at)}–{formatTime(e.end_at)}</span>{renderEvent(e)}<small>{calFor(e.calendar_id)?.name}</small></div>):<p className="cal-no-events">Sin eventos</p>}</div>;})}</div>}
      {!!calendars.length&&<div className="cal-share-bar"><Link2 size={16}/><span>Enlaces privados por calendario (requieren iniciar sesión):</span>{calendars.map(c=><button key={c.id} onClick={()=>navigator.clipboard?.writeText(`${window.location.origin}${c.url}`)} title={`Copiar URL: ${c.name}`}><Copy size={14}/>{c.name}</button>)}</div>}
    </>}
    {(editor||createWorkspace||createCalendar||showMembers||showLinks||showResources)&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget){setEditor(false);setCreateWorkspace(false);setCreateCalendar(false);setEditingCalendarId('');setCalendarName('');setShowMembers(false);setShowLinks(false);setShowResources(false);}}}><div className="modal-panel cal-modal" role="dialog" aria-modal="true" aria-label="Gestión de calendarios"><div className="modal-header"><h2>{editor?(editing?(canEdit?'Editar evento':'Detalle del evento'):'Nuevo evento'):createWorkspace?'Nueva empresa':createCalendar?(editingCalendarId?'Renombrar calendario':'Nuevo calendario'):showLinks?'Conexiones Odoo asociadas':showResources?'Personas y recursos':'Accesos de empresa'}</h2><button onClick={()=>{setEditor(false);setCreateWorkspace(false);setCreateCalendar(false);setEditingCalendarId('');setCalendarName('');setShowMembers(false);setShowLinks(false);setShowResources(false);}} aria-label="Cerrar"><X size={20}/></button></div>
      {createWorkspace&&<form className="modal-form" onSubmit={saveWorkspace}><label>Nombre de empresa<input name="company-name" required maxLength={120} value={companyName} onChange={e=>setCompanyName(e.target.value)} placeholder="Ej. OPTIMA B2B"/></label><button className="button primary" disabled={busy}>Crear empresa</button></form>}
      {createCalendar&&<form className="modal-form" onSubmit={saveCalendar}><label>Nombre de calendario<input name="calendar-name" required maxLength={120} value={calendarName} onChange={e=>setCalendarName(e.target.value)} placeholder="Ej. Visitas comerciales"/></label><button className="button primary" disabled={busy}>{editingCalendarId?'Guardar nombre':'Crear calendario'}</button></form>}
      {showResources&&<div className="modal-form"><p>Las reservas de una misma persona o recurso se comprueban entre todos los calendarios de esta empresa. Cada recurso tiene su propia zona horaria.</p>
        <div className="cal-members">{resources.map(r=><div key={r.id}><b>{r.name}</b><span>{r.timezone}</span><button type="button" onClick={()=>{setEditingResourceId(r.id);setNewResourceName(r.name);setResourceTimezone(r.timezone);setWorkingHours({...r.weekly_hours});}}>Editar</button></div>)}</div>
        <form className="modal-form" onSubmit={saveResource}><label>Nombre de persona, sala o recurso<input name="resource-name" required maxLength={120} value={newResourceName} onChange={e=>setNewResourceName(e.target.value)}/></label>
          <label>Zona horaria del recurso<select name="resource-timezone" value={resourceTimezone} onChange={e=>setResourceTimezone(e.target.value)}><option value="Europe/Madrid">España peninsular (Madrid)</option><option value="Atlantic/Canary">Canarias</option><option value="Europe/Lisbon">Lisboa</option><option value="UTC">UTC</option></select></label>
          <p className="form-note">Jornada semanal para nuevas reservas (los días no marcados no son laborables).</p>
          {['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'].map((name,i)=>{const key=String(i),hours=workingHours[key];return <div className="cal-hours-row" key={key}><label><input name={`workday-${i}`} type="checkbox" checked={!!hours} onChange={e=>setWorkingHours(prev=>{const next={...prev};if(e.target.checked)next[key]=['09:00','18:00'];else delete next[key];return next;})}/> {name}</label>{hours&&<><input aria-label={`${name} inicio`} type="time" value={hours[0]} onChange={e=>setWorkingHours(prev=>({...prev,[key]:[e.target.value,prev[key][1]] as [string,string]}))}/><input aria-label={`${name} fin`} type="time" value={hours[1]} onChange={e=>setWorkingHours(prev=>({...prev,[key]:[prev[key][0],e.target.value] as [string,string]}))}/></>}</div>;})}
          <button className="button primary" disabled={busy}>{editingResourceId?"Guardar recurso":"Añadir recurso"}</button>{editingResourceId&&<button type="button" className="button secondary" onClick={()=>{setEditingResourceId('');setNewResourceName('');}}>Cancelar edición</button>}</form></div>}
      {showLinks&&<div className="modal-form"><p>Una empresa puede asociar varias conexiones Odoo. El calendario sigue siendo independiente y funciona incluso sin ellas.</p>
        <div className="cal-members">{linkedSources.length?linkedSources.map(c=><div key={c.id}><b>{c.alias}</b><span>Vinculada</span><button type="button" onClick={()=>void unlink(c.id)} title="Desvincular"><Trash2 size={16}/></button></div>):<p>No hay conexiones Odoo asociadas.</p>}</div>
        <form className="modal-form" onSubmit={attachLink}><label>Conexión Odoo<select name="calendar-odoo-link" required value={connectionToLink} onChange={e=>setConnectionToLink(e.target.value)}><option value="">Seleccionar conexión</option>{availableLinks.filter(c=>!linkedSources.some(link=>link.id===c.id)).map(c=><option key={c.id} value={c.id}>{c.alias}</option>)}</select></label><button className="button primary" disabled={busy||!connectionToLink}>Asociar conexión</button></form>
      </div>}
      {showMembers&&<div className="modal-form"><p>Los lectores consultan; los editores también pueden gestionar citas y calendarios.</p><div className="cal-members">{members.map(m=><div key={m.id}><b>{m.username}</b><span>{m.role}</span>{m.role!=='owner'&&<button onClick={async()=>{if(window.confirm('¿Retirar acceso?')){try{await api(`/workspaces/${workspaceId}/members/${m.id}`,{method:'DELETE'});await loadMembers();}catch(e){setError((e as Error).message);}}}}><Trash2 size={15}/></button>}</div>)}</div><form className="modal-form" onSubmit={shareWorkspace}><label>Usuario existente<input name="shared-username" value={memberUsername} onChange={e=>setMemberUsername(e.target.value)} required/></label><label>Permiso<select name="member-role" value={memberRole} onChange={e=>setMemberRole(e.target.value as 'viewer'|'editor')}><option value="viewer">Lector</option><option value="editor">Editor</option></select></label><button className="button primary" disabled={busy}>Compartir acceso</button></form></div>}
      {error&&<div className="cal-error" role="alert">{error}</div>}
      {editor&&<form className="modal-form" onSubmit={saveEvent}>
        <label>Calendario<select name="event-calendar" required value={targetCalendar} disabled={!!editing} onChange={e=>setTargetCalendar(e.target.value)}>{calendars.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label>Persona o recurso (opcional)<select name="event-resource" value={eventForm.resource_id} onChange={e=>setEventForm(p=>({...p,resource_id:e.target.value}))}><option value="">Sin recurso asignado</option>{resources.filter(r=>calFor(targetCalendar)?.workspace_id===r.workspace_id).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
        <label>Título<input name="event-title" maxLength={180} required value={eventForm.title} onChange={e=>setEventForm(p=>({...p,title:e.target.value}))}/></label>
        <div className="form-columns"><label>Inicio<input name="event-start" type="datetime-local" required value={eventForm.start} onChange={e=>setEventForm(p=>({...p,start:e.target.value}))}/></label><label>Fin<input name="event-end" type="datetime-local" required value={eventForm.end} onChange={e=>setEventForm(p=>({...p,end:e.target.value}))}/></label></div>
        <div className="form-columns"><label>Tipo<select name="event-kind" value={eventForm.kind} onChange={e=>setEventForm(p=>({...p,kind:e.target.value as Event['kind'],blocks_availability:!(e.target.value==='reminder'||e.target.value==='task')}))}>{Object.entries(kindNames).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><label>Estado<select name="event-status" value={eventForm.status} onChange={e=>setEventForm(p=>({...p,status:e.target.value}))}><option value="confirmed">Confirmado</option><option value="tentative">Provisional</option><option value="cancelled">Cancelado</option></select></label></div>
        <label>Ubicación<input name="event-location" maxLength={250} value={eventForm.location} onChange={e=>setEventForm(p=>({...p,location:e.target.value}))}/></label>
        <label>Notas<textarea name="event-description" maxLength={4000} rows={3} value={eventForm.description} onChange={e=>setEventForm(p=>({...p,description:e.target.value}))}/></label>
        <div className="form-columns"><label>Recordatorio en minutos<input name="event-reminder" type="number" min={0} max={10080} value={eventForm.reminder_minutes} onChange={e=>setEventForm(p=>({...p,reminder_minutes:e.target.value}))}/></label><label className="cal-checkbox"><input name="event-blocks" type="checkbox" checked={eventForm.blocks_availability} onChange={e=>setEventForm(p=>({...p,blocks_availability:e.target.checked}))}/> Bloquea disponibilidad</label></div>
        {!editing&&<div className="form-columns"><label>Repetir<select name="event-repeat" value={eventForm.repeat} onChange={e=>setEventForm(p=>({...p,repeat:e.target.value as EventForm['repeat']}))}><option value="none">No repetir</option><option value="daily">Diariamente</option><option value="weekly">Semanalmente</option></select></label>{eventForm.repeat!=='none'&&<label>Hasta<input type="date" name="event-until" required value={eventForm.until} onChange={e=>setEventForm(p=>({...p,until:e.target.value}))}/></label>}</div>}
        {editing?.series_id&&canEdit&&<label>Aplicar cambios a<select name="series-scope" value={editScope} onChange={e=>setEditScope(e.target.value as 'single'|'following'|'all')}><option value="single">Solo esta cita</option><option value="following">Esta y las siguientes</option><option value="all">Toda la serie</option></select></label>}
        <p className="form-note"><Clock3 size={14}/> Las horas de edición se muestran en la zona horaria del dispositivo; los recursos usan su zona horaria configurada. Los avisos automáticos se enviarán a los usuarios que los activen en Avisos y móvil. Las repeticiones se crean como eventos individuales.</p>
        <div className="modal-buttons">{editing&&canEdit&&<button type="button" className="button icon-danger" disabled={busy} onClick={()=>void deleteEvent()}><Trash2 size={16}/> Eliminar</button>}
          <button className="button secondary" type="button" onClick={()=>setEditor(false)}>Cerrar</button>{canEdit&&<button type="submit" className="button primary" disabled={busy}><Save size={16}/> Guardar</button>}</div>
      </form>}
      </div></div>}
    {showIntegrations&&canManage&&<CalendarIntegrations workspaceId={workspaceId} calendars={calendars} onClose={()=>setShowIntegrations(false)}/>}
  </section>;
}
