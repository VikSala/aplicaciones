'use client';
import {FormEvent, useCallback, useEffect, useState} from 'react';
import {BellRing, CheckCircle2, Mail, RefreshCcw, Send, ShieldCheck} from 'lucide-react';
import {api, dateFmt} from '@/lib/api';

type Preferences = {recipient_email: string; alerts_enabled: boolean;
  minimum_severity: 'info' | 'warning' | 'critical';
  digest_frequency: 'none' | 'daily' | 'weekly'; digest_hour: number; smtp_configured: boolean};
type Delivery = {id: string; kind: 'test' | 'alert' | 'digest'; state: string;
  attempts: number; created_at: string; sent_at: string | null; last_error_code: string | null};
const defaults: Preferences = {recipient_email:'', alerts_enabled:false,
  minimum_severity:'warning', digest_frequency:'none', digest_hour:8, smtp_configured:false};
const states: Record<string,string> = {
  pending:'En cola', sending:'Enviando', sent:'Enviado', failed:'Fallido', skipped:'Omitido'};
const kinds: Record<string,string> = {test:'Prueba', alert:'Alerta', digest:'Resumen'};

export function NotificationSettings() {
  const [prefs, setPrefs] = useState<Preferences>(defaults);
  const [history, setHistory] = useState<Delivery[]>([]);
  const [savedEmail, setSavedEmail] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const load = useCallback(async()=>{
    try {
      const [p, h] = await Promise.all([
        api<Preferences>('/notification-preferences'),
        api<Delivery[]>('/notification-deliveries')]);
      setPrefs(p); setSavedEmail(p.recipient_email || ''); setHistory(h); setError('');
    } catch(e) {setError((e as Error).message);} finally {setLoading(false);}
  }, []);
  useEffect(()=>{void load();},[load]);
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true);setStatus('');setError('');
    try {
      const result = await api<Preferences>('/notification-preferences', {
        method:'PUT',body:JSON.stringify({...prefs, recipient_email:prefs.recipient_email.trim() || null})});
      setPrefs(result);setStatus('Preferencias guardadas.');
      await load();
    } catch(e){setError((e as Error).message);} finally{setBusy(false);}
  }
  async function sendTest() {
    setBusy(true);setStatus('');setError('');
    try {
      await api('/notification-test',{method:'POST'});
      setStatus('Prueba puesta en cola. Pulsa Actualizar para consultar el estado.');
      await load();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="notification-settings" aria-label="Notificaciones por correo">
    <div className="notification-head"><div><h2><Mail size={20}/> Notificaciones por correo</h2>
      <p>Opcionales y privadas: decide si quieres recibir avisos o informes de tus propios controles.</p></div>
      <div className={prefs.smtp_configured ? 'mail-status ready' : 'mail-status'}>
        {prefs.smtp_configured ? <CheckCircle2 size={15}/> : <ShieldCheck size={15}/>}
        {prefs.smtp_configured ? 'SMTP configurado' : 'SMTP pendiente en servidor'}
      </div></div>
    {!prefs.smtp_configured && <div className="mail-tip">El envío de correos todavía no está disponible. Contacta con el administrador para activarlo; los avisos de la plataforma seguirán funcionando.</div>}
    {loading ? <p>Cargando preferencias...</p> : <form className="notification-form" onSubmit={save}>
      <label>Correo destinatario
        <input name="notification-email" type="email" placeholder="avisos@empresa.es" value={prefs.recipient_email || ''}
          maxLength={254} onChange={e=>setPrefs(p=>({...p,recipient_email:e.target.value}))}/>
      </label>
      <label className="notification-check"><input name="notification-alerts-enabled" type="checkbox" checked={prefs.alerts_enabled}
        onChange={e=>setPrefs(p=>({...p,alerts_enabled:e.target.checked}))}/>
        Enviarme un correo cuando se abra una alerta nueva</label>
      {prefs.alerts_enabled && <label>Importancia mínima de los avisos
        <select name="notification-minimum-severity" value={prefs.minimum_severity} onChange={e=>setPrefs(p=>({...p,minimum_severity:e.target.value as Preferences['minimum_severity']}))}>
          <option value="info">Todos (informativo y superior)</option>
          <option value="warning">Advertencias y críticos</option>
          <option value="critical">Solo críticos</option>
        </select></label>}
      <label>Resumen periódico de mis controles
        <select name="notification-digest-frequency" value={prefs.digest_frequency} onChange={e=>setPrefs(p=>({...p,digest_frequency:e.target.value as Preferences['digest_frequency']}))}>
          <option value="none">No enviar resúmenes</option><option value="daily">Diario</option>
          <option value="weekly">Semanal (lunes)</option>
        </select></label>
      {prefs.digest_frequency !== 'none' && <label>Hora de envío (Europe/Madrid)
        <select name="notification-digest-hour" value={prefs.digest_hour} onChange={e=>setPrefs(p=>({...p,digest_hour:Number(e.target.value)}))}>
          {Array.from({length:24},(_,i)=><option key={i} value={i}>{String(i).padStart(2,'0')}:00</option>)}
        </select></label>}
      <div className="notification-actions"><button type="submit" className="button primary" disabled={busy}><BellRing size={16}/> Guardar preferencias</button>
        <button type="button" className="button secondary" disabled={busy || !prefs.smtp_configured || !prefs.recipient_email || prefs.recipient_email.trim() !== savedEmail}
          onClick={sendTest}><Send size={15}/> Enviar correo de prueba</button></div>
      <p className="notification-disclaimer">Los mensajes se enviarán únicamente al correo que configures.</p>
    </form>}
    {status && <p role="status" className="notification-success">{status}</p>}
    {error && <p role="alert" className="alert-error">{error}</p>}
    <div className="notification-history-head"><h3>Últimos envíos</h3><button type="button" className="button secondary" onClick={()=>void load()}><RefreshCcw size={14}/> Actualizar</button></div>
    {!history.length ? <p className="notification-empty">Aún no hay envíos. Ningún correo se enviará sin que lo actives.</p> :
      <div className="notification-history">{history.slice(0,15).map(item=><div key={item.id} className="notification-history-row">
        <span>{kinds[item.kind] || item.kind}</span><span>{dateFmt(item.created_at)}</span>
        <strong className={`delivery-state ${item.state}`}>{states[item.state] || item.state}</strong>
        {item.last_error_code && <small title="Contacta con el administrador si el problema persiste">No se pudo completar el envío</small>}
      </div>)}</div>}
  </section>;
}
