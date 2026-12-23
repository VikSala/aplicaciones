'use client';
import {FormEvent, useCallback, useEffect, useMemo, useState} from 'react';
import {Bot, CalendarDays, Copy, Download, Link2, ShieldCheck, Trash2, X} from 'lucide-react';
import {api} from '@/lib/api';

type Calendar = {id:string; name:string; workspace_id:string};
type Agent = {id:string; name:string; calendar_id:string; can_write:boolean; hint:string; expires_at:string; revoked_at:string|null};
type Feed = {id:string; name:string; include_details:boolean; expires_at:string; revoked_at:string|null};

export default function CalendarIntegrations({workspaceId,calendars,onClose}:{workspaceId:string;calendars:Calendar[];onClose:()=>void}) {
  const [calendarId,setCalendarId]=useState(calendars[0]?.id||'');
  const [agents,setAgents]=useState<Agent[]>([]);
  const [feeds,setFeeds]=useState<Feed[]>([]);
  const [agentName,setAgentName]=useState('Asistente telefónico');
  const [agentWrite,setAgentWrite]=useState(false);
  const [agentDays,setAgentDays]=useState(90);
  const [feedName,setFeedName]=useState('Calendario externo');
  const [feedDetails,setFeedDetails]=useState(false);
  const [secret,setSecret]=useState<{kind:'agent'|'feed';value:string}|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const load=useCallback(async()=>{
    const list=await api<Agent[]>(`/workspaces/${workspaceId}/agent-credentials`);
    setAgents(list);
  },[workspaceId]);
  const loadFeeds=useCallback(async()=>{
    if(!calendarId){setFeeds([]);return;}
    setFeeds(await api<Feed[]>(`/calendars/${calendarId}/feeds`));
  },[calendarId]);
  useEffect(()=>{void load().catch(e=>setError((e as Error).message));},[load]);
  useEffect(()=>{setSecret(null);void loadFeeds().catch(e=>setError((e as Error).message));},[loadFeeds]);
  const exportHref=useMemo(()=>{
    if(!calendarId)return '#';
    const start=new Date();start.setDate(start.getDate()-30);
    const end=new Date();end.setDate(end.getDate()+335);
    return `/api/v1/calendars/${encodeURIComponent(calendarId)}/export.ics?${new URLSearchParams({start:start.toISOString(),end:end.toISOString()})}`;
  },[calendarId]);
  async function makeAgent(e:FormEvent){
    e.preventDefault();if(!calendarId)return;setBusy(true);setError('');setSecret(null);
    try{
      const a=await api<Agent&{token:string}>(`/workspaces/${workspaceId}/agent-credentials`,{method:'POST',body:JSON.stringify({name:agentName,calendar_id:calendarId,can_write:agentWrite,expires_days:agentDays})});
      setSecret({kind:'agent',value:a.token});await load();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function makeFeed(e:FormEvent){
    e.preventDefault();if(!calendarId)return;setBusy(true);setError('');setSecret(null);
    try{
      const f=await api<Feed&{url:string}>(`/calendars/${calendarId}/feeds`,{method:'POST',body:JSON.stringify({name:feedName,include_details:feedDetails})});
      setSecret({kind:'feed',value:`${window.location.origin}${f.url}`});await loadFeeds();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function revokeAgent(id:string){
    if(!window.confirm('¿Revocar esta credencial de IA? Se bloqueará inmediatamente.'))return;
    setBusy(true);setError('');setSecret(null);
    try{await api(`/workspaces/${workspaceId}/agent-credentials/${id}`,{method:'DELETE'});await load();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function revokeFeed(id:string){
    if(!window.confirm('¿Revocar esta suscripción? Google y Apple dejarán de poder actualizarla.'))return;
    setBusy(true);setError('');setSecret(null);
    try{await api(`/calendars/${calendarId}/feeds/${id}`,{method:'DELETE'});await loadFeeds();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function copy(){
    if(!secret)return;
    try{await navigator.clipboard.writeText(secret.value);}catch{setError('Selecciona y copia manualmente el texto mostrado.');}
  }
  return <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)onClose();}}>
    <div className="modal-panel cal-modal cal-integrations" role="dialog" aria-modal="true" aria-label="Integraciones y acceso para IA">
      <div className="modal-header"><h2>Integraciones y agentes IA</h2><button type="button" onClick={onClose} aria-label="Cerrar integraciones"><X size={20}/></button></div>
      <div className="modal-form">
        <p className="form-note">El calendario sigue siendo de la plataforma. Estas credenciales no dan acceso a Odoo ni a otras empresas.</p>
        <label>Calendario<select name="integration-calendar" value={calendarId} onChange={e=>setCalendarId(e.target.value)}>{calendars.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        {error&&<div className="cal-error" role="alert">{error}</div>}
        {secret&&<div className="cal-secret" role="status"><b>{secret.kind==='agent'?'Token privado de agente':'Enlace privado ICS'} — mostrar solo una vez</b><p>No lo publiques ni lo compartas fuera del sistema autorizado. Puedes revocarlo desde esta ventana.</p><textarea aria-label="Credencial recién creada" value={secret.value} readOnly rows={3} onFocus={e=>e.currentTarget.select()}/><button className="button secondary" type="button" onClick={()=>void copy()}><Copy size={15}/> Copiar</button></div>}
        <section className="cal-integrations-section"><h3><Bot size={18}/> Credenciales para asistentes</h3><p>Una credencial pertenece a un calendario. La lectura consulta huecos; la escritura permite crear y gestionar únicamente citas de agentes. Caducidad máxima de 90 días.</p>
          <form className="modal-form" onSubmit={makeAgent}><label>Nombre del agente<input name="agent-name" required minLength={2} maxLength={100} value={agentName} onChange={e=>setAgentName(e.target.value)}/></label>
            <div className="form-columns"><label>Validez<select name="agent-days" value={agentDays} onChange={e=>setAgentDays(Number(e.target.value))}><option value={30}>30 días</option><option value={60}>60 días</option><option value={90}>90 días</option></select></label><label>Permiso<select name="agent-mode" value={String(agentWrite)} onChange={e=>setAgentWrite(e.target.value==='true')}><option value="false">Solo consulta</option><option value="true">Gestionar citas</option></select></label></div>
            <button className="button primary" type="submit" disabled={busy||!calendarId}><ShieldCheck size={15}/> Crear token privado</button>
          </form>
          <div className="cal-members">{agents.filter(a=>a.calendar_id===calendarId).map(a=><div key={a.id}><b>{a.name}</b><span>{a.revoked_at?'Revocado':new Date(a.expires_at)<=new Date()?'Caducado':`${a.can_write?'Lectura y escritura':'Solo lectura'} · ···${a.hint} · Hasta ${new Date(a.expires_at).toLocaleDateString('es-ES')}`}</span>{!a.revoked_at&&<button type="button" disabled={busy} aria-label={`Revocar ${a.name}`} onClick={()=>void revokeAgent(a.id)}><Trash2 size={16}/></button>}</div>)}</div>
        </section>
        <section className="cal-integrations-section"><h3><CalendarDays size={18}/> Calendarios ICS</h3>
          <p>Descarga un archivo ICS con autenticación o crea un enlace privado de suscripción de solo lectura para Google Calendar, Apple Calendar u otras aplicaciones. La suscripción muestra por defecto solo los horarios ocupados.</p>
          <a className="button secondary" href={exportHref} download="calendar.ics"><Download size={15}/> Exportar ICS (12 meses)</a>
          <form className="modal-form" onSubmit={makeFeed}><label>Nombre de la suscripción<input name="feed-name" required minLength={2} maxLength={100} value={feedName} onChange={e=>setFeedName(e.target.value)}/></label>
            <label className="cal-checkbox"><input name="feed-details" type="checkbox" checked={feedDetails} onChange={e=>setFeedDetails(e.target.checked)}/> Compartir títulos y detalles de los eventos (menos privado)</label>
            <button className="button secondary" type="submit" disabled={busy||!calendarId}><Link2 size={15}/> Crear enlace de suscripción</button>
          </form>
          <div className="cal-members">{feeds.map(f=><div key={f.id}><b>{f.name}</b><span>{f.revoked_at?'Revocada':new Date(f.expires_at)<=new Date()?'Caducada':`${f.include_details?'Detalles incluidos':'Solo ocupación'} · Hasta ${new Date(f.expires_at).toLocaleDateString('es-ES')}`}</span>{!f.revoked_at&&<button type="button" disabled={busy} aria-label={`Revocar suscripción ${f.name}`} onClick={()=>void revokeFeed(f.id)}><Trash2 size={16}/></button>}</div>)}</div>
        </section>
      </div>
    </div>
  </div>;
}
