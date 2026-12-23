'use client';
import {FormEvent, useEffect, useState} from 'react';
import {Bell, Download, Smartphone, X} from 'lucide-react';
import {api} from '@/lib/api';

type Preferences = {
  email_enabled:boolean; push_enabled:boolean; recipient_email:string;
  email_available:boolean; push_available:boolean; vapid_public_key:string; registered_devices:number;
};
type InstallPrompt = Event & {prompt: () => Promise<void>; userChoice: Promise<{outcome:string}>};

function fromBase64Url(value:string): ArrayBuffer {
  const chars = atob(value.replace(/-/g,'+').replace(/_/g,'/') + '='.repeat((4-value.length%4)%4));
  // A concrete ArrayBuffer is accepted by PushSubscriptionOptions in all supported DOM typings.
  // Returning Uint8Array<ArrayBufferLike> breaks the strict TypeScript check with Next.js 16.
  const buffer = new ArrayBuffer(chars.length);
  const bytes = new Uint8Array(buffer);
  for (let i=0;i<chars.length;i++) bytes[i]=chars.charCodeAt(i);
  return buffer;
}

export default function CalendarMobileTools(){
  const [installPrompt,setInstallPrompt]=useState<InstallPrompt|null>(null);
  const [installed,setInstalled]=useState(false);
  const [open,setOpen]=useState(false);
  const [prefs,setPrefs]=useState<Preferences|null>(null);
  const [email,setEmail]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [message,setMessage]=useState('');
  const [currentDevice,setCurrentDevice]=useState(false);
  const browserPush=typeof window!=='undefined'&&'serviceWorker' in navigator&&'PushManager' in window&&'Notification' in window&&window.isSecureContext;

  useEffect(()=>{
    setInstalled(window.matchMedia('(display-mode: standalone)').matches || Boolean((navigator as Navigator & {standalone?:boolean}).standalone));
    const listen=(e:Event)=>{e.preventDefault();setInstallPrompt(e as InstallPrompt);};
    const done=()=>{setInstalled(true);setInstallPrompt(null);};
    window.addEventListener('beforeinstallprompt',listen);
    window.addEventListener('appinstalled',done);
    return()=>{window.removeEventListener('beforeinstallprompt',listen);window.removeEventListener('appinstalled',done);};
  },[]);
  useEffect(()=>{
    if(!open)return;
    void api<Preferences>('/calendar-notification-preferences').then(p=>{
      setPrefs(p);setEmail(p.recipient_email);
      if('serviceWorker' in navigator)void navigator.serviceWorker.getRegistration('/').then(r=>r?.pushManager.getSubscription()).then(s=>setCurrentDevice(!!s)).catch(()=>{});
    }).catch(e=>setError((e as Error).message));
  },[open]);

  async function install(){
    if(!installPrompt)return;
    await installPrompt.prompt();
    await installPrompt.userChoice;
    setInstallPrompt(null);
  }
  async function saveEmail(e:FormEvent){
    e.preventDefault();if(!prefs)return;
    setBusy(true);setError('');setMessage('');
    try{
      const next=await api<Preferences>('/calendar-notification-preferences',{method:'PUT',body:JSON.stringify({
        email_enabled: prefs.email_available && !!email.trim(),push_enabled:prefs.push_enabled,recipient_email:email.trim()})});
      setPrefs(next);setMessage(next.email_enabled?'Recordatorios por correo activados.':'Recordatorios por correo desactivados.');
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function togglePush(){
    if(!prefs||!browserPush||!prefs.push_available)return;
    setBusy(true);setError('');setMessage('');
    try{
      // Request browser permission directly in the click gesture (iOS requires it).
      if(!prefs.push_enabled || !currentDevice){
        const permission=await Notification.requestPermission();
        if(permission!=='granted')throw new Error('Debes permitir las notificaciones en el navegador.');
      }
      const registration=await navigator.serviceWorker.ready;
      const existing=await registration.pushManager.getSubscription();
      if(prefs.push_enabled&&existing){
        await api('/calendar-push-subscriptions',{method:'DELETE',body:JSON.stringify({endpoint:existing.endpoint})});
        await existing.unsubscribe();setCurrentDevice(false);
        const next=await api<Preferences>('/calendar-notification-preferences',{method:'PUT',body:JSON.stringify({
          email_enabled:prefs.email_enabled,push_enabled:false,recipient_email:email})});
        setPrefs(next);setMessage('Notificaciones push desactivadas para tu cuenta.');
      }else{
        const subscription=existing || await registration.pushManager.subscribe({
          userVisibleOnly:true,applicationServerKey:fromBase64Url(prefs.vapid_public_key)});
        const json=subscription.toJSON();
        const next=await api<Preferences>('/calendar-push-subscriptions',{method:'POST',body:JSON.stringify({
          endpoint:subscription.endpoint,keys:json.keys})});
        setCurrentDevice(true);setPrefs(next);setMessage('Este dispositivo ya puede recibir recordatorios.');
      }
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <div className="calendar-mobile-tools">
    {installPrompt&&!installed&&<button className="button secondary" type="button" onClick={()=>void install()}><Download size={16}/> Instalar app</button>}
    <button className="button secondary" type="button" onClick={()=>setOpen(v=>!v)} aria-expanded={open}><Bell size={16}/> Avisos y móvil</button>
    {open&&<div className="cal-notice-settings" role="region" aria-label="Avisos de calendario">
      <div className="cal-notice-header"><strong><Smartphone size={18}/> Instalación y recordatorios</strong><button type="button" aria-label="Cerrar ajustes" onClick={()=>setOpen(false)}><X size={17}/></button></div>
      <p className="form-note">Esta agenda funciona como PWA y puede añadirse a la pantalla de inicio. Los avisos son opcionales y se envían solo para calendarios a los que tienes acceso.</p>
      {!installed&&!installPrompt&&<p className="form-note">Para instalarla, utiliza «Añadir a pantalla de inicio» en el menú del navegador (en iPhone, Compartir). Necesitas HTTPS o localhost.</p>}
      {installed&&<p className="cal-notice-ok">Aplicación instalada en este dispositivo.</p>}
      {!prefs?<p className="form-note">Cargando preferencias…</p>:<>
        <form onSubmit={saveEmail} className="cal-notice-form">
          <label>Correo para recordatorios<input name="calendar-reminder-email" type="email" placeholder="tu@empresa.es" value={email} disabled={!prefs.email_available||busy} onChange={e=>setEmail(e.target.value)}/></label>
          <button className="button secondary" type="submit" disabled={busy||!prefs.email_available}>{prefs.email_enabled?'Guardar / desactivar correo':'Activar correo'}</button>
          {!prefs.email_available&&<small>El administrador debe configurar SMTP para activar estos avisos.</small>}
          {prefs.email_enabled&&<small>Para desactivarlos, vacía el correo y guarda.</small>}
        </form>
        <div className="cal-notice-push">
          <strong>Notificaciones en este dispositivo</strong>
          <p className="form-note">Los avisos push no muestran datos privados en la pantalla bloqueada. Es necesario conceder permiso.</p>
          <button className="button secondary" type="button" disabled={busy||!browserPush||!prefs.push_available} onClick={()=>void togglePush()}>
            {prefs.push_enabled&&currentDevice?'Desactivar push':'Activar notificaciones push'}
          </button>
          {!browserPush&&<small>Este navegador no permite push en este contexto. En iOS instala primero la aplicación desde la pantalla de inicio.</small>}
          {browserPush&&!prefs.push_available&&<small>El administrador debe configurar las claves VAPID para activar push.</small>}
          {prefs.registered_devices>0&&<small>{prefs.registered_devices} dispositivo(s) registrados en tu cuenta.</small>}
        </div>
      </>}
      {error&&<p className="cal-error" role="alert">{error}</p>}
      {message&&<p className="cal-notice-ok" role="status">{message}</p>}
    </div>}
  </div>;
}
