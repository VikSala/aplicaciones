'use client';
import {FormEvent, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Activity, ArrowDownRight, ArrowLeft, ArrowRight, BriefcaseBusiness, CheckCircle2, CircleHelp, Clock3, CloudDownload, Database, FileWarning, LayoutDashboard, LockKeyhole, LogOut, Menu, Plus, RefreshCcw, Search, Settings2, Pencil, Copy, ArrowUp, ArrowDown, ShieldCheck, ShoppingBag, Trash2, X, Zap, Download, BellRing, CalendarDays} from 'lucide-react';
import {api, Control, Source, Person, MetricsEnvelope, SyncStatus, OdooCatalog, CommerceChannel, dateFmt, kindLabel, pretty} from '@/lib/api';
import {Trend} from '@/components/Trend';
import {HistoryPanel} from '@/components/HistoryPanel';
import {InstallationsTable} from '@/components/InstallationsTable';
import {TemporalPanel} from '@/components/TemporalPanel';
import {CommercePanel} from '@/components/CommercePanel';
import {AlertPanel} from '@/components/AlertPanel';
import {AlertInbox} from '@/components/AlertInbox';
import {NotificationSettings} from '@/components/NotificationSettings';
import {CalendarWorkspace} from '@/components/CalendarWorkspace';
import {mergeMetrics, mergeStatuses} from '@/lib/dashboardState';

type Screen = 'overview' | 'connections' | 'settings' | 'alerts' | 'calendars';
type FormConnection = {alias: string; url: string; database: string; login: string; password: string};
const blankConnection: FormConnection = {alias: '', url: '', database: '', login: '', password: ''};
const icons = {ecommerce: ShoppingBag, installations: Zap, remote_work: BriefcaseBusiness};
const kinds = ['ecommerce', 'installations', 'remote_work'] as const;

function IconControl({kind, size=20}: {kind: Control['kind']; size?: number}) { const Icon = icons[kind]; return <Icon size={size}/>; }

function Message({message, dismiss}: {message: string | null; dismiss: () => void}) {return message ? <div className="toast" role="alert"><FileWarning size={18}/>{message}<button aria-label="Cerrar aviso" onClick={dismiss}><X size={16}/></button></div> : null;}

export default function Home() {
  const [me, setMe] = useState<Person | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [sources, setSources] = useState<Source[]>([]);
  const [controls, setControls] = useState<Control[]>([]);
  const [screen, setScreen] = useState<Screen>('overview');
  const [selected, setSelected] = useState<string | null>(null);
  const [modal, setModal] = useState<'connection' | 'control' | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<OdooCatalog | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState(''); const [inviteCode, setInviteCode] = useState('');
  const [connectionForm, setConnectionForm] = useState<FormConnection>(blankConnection);
  const [title, setTitle] = useState(''); const [kind, setKind] = useState<Control['kind']>('ecommerce');
  const [connectionId, setConnectionId] = useState(''); const [companyId, setCompanyId] = useState('');
  const [controlImageData, setControlImageData] = useState(''); const [controlImageError, setControlImageError] = useState('');
  const [userId, setUserId] = useState(''); const [employeeId, setEmployeeId] = useState(''); const [projectId, setProjectId] = useState('');
  const [productId, setProductId] = useState(''); const [categoryId, setCategoryId] = useState('');
  const [productQuery, setProductQuery] = useState(''); const [categoryQuery, setCategoryQuery] = useState('');
  const [products, setProducts] = useState<Array<{id: number; name: string}>>([]);
  const [categories, setCategories] = useState<Array<{id: number; name: string}>>([]);
  const [commerceLookupError, setCommerceLookupError] = useState('');
  const [commerceChannels, setCommerceChannels] = useState<Record<string, CommerceChannel>>({});
  const [metrics, setMetrics] = useState<Record<string, MetricsEnvelope>>({});
  const [statuses, setStatuses] = useState<Record<string, SyncStatus>>({});
  const [mobileNav, setMobileNav] = useState(false);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  // Invalidate polls from a previous account or a superseded set of controls.
  const pollGeneration = useRef(0);

  const load = useCallback(async () => {
    const [cs, ss] = await Promise.all([api<Control[]>('/controls'), api<Source[]>('/odoo-connections')]);
    setControls(cs); setSources(ss);
  }, []);
  useEffect(() => {
    api<Person>('/me').then(async u => {setMe(u); await load();}).catch(() => {}).finally(() => setAuthChecked(true));
  }, [load]);

  // Pickers always consult the selected connection under its own Odoo permissions.
  useEffect(() => {
    if (modal !== 'control' || !connectionId) {setCatalog(null); setCatalogError(null); return;}
    let cancelled = false;
    setCatalogLoading(true); setCatalogError(null);
    const params = new URLSearchParams({kind});
    if (companyId) params.set('company_id', companyId);
    api<OdooCatalog>(`/odoo-connections/${encodeURIComponent(connectionId)}/catalog?${params}`)
      .then(value => {if (!cancelled) setCatalog(value);})
      .catch(e => {if (!cancelled) {setCatalog(null); setCatalogError((e as Error).message);}})
      .finally(() => {if (!cancelled) setCatalogLoading(false);});
    return () => {cancelled = true;};
  }, [modal, connectionId, companyId, kind]);

  useEffect(() => {
    if (modal !== 'control' || kind !== 'ecommerce' || !connectionId) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setCommerceLookupError('');
      for (const [model, query, setter] of ([
        ['products', productQuery, setProducts], ['categories', categoryQuery, setCategories]
      ] as const)) {
        const args = new URLSearchParams({model, query});
        if (companyId) args.set('company_id', companyId);
        api<{items: Array<{id: number; name: string}>; truncated: boolean}>(
          `/odoo-connections/${encodeURIComponent(connectionId)}/ecommerce-options?${args}`,
          {signal: controller.signal})
          .then(data => {if (!controller.signal.aborted) setter(data.items);})
          .catch(error => {if (!controller.signal.aborted) setCommerceLookupError((error as Error).message);});
      }
    }, 300);
    return () => {clearTimeout(timer); controller.abort();};
  }, [modal, kind, connectionId, companyId, productQuery, categoryQuery]);

  function openControlEditor(control?: Control) {
    setError(null);
    setEditingId(control?.id ?? null);
    setTitle(control?.title ?? '');
    setKind(control?.kind ?? 'ecommerce');
    setConnectionId(control?.connection_id ?? sources[0]?.id ?? '');
    setCompanyId(control?.company_id ? String(control.company_id) : '');
    setControlImageData(control?.image_data || '');
    setControlImageError('');
    setUserId(control?.options?.assignee_user_id ? String(control.options.assignee_user_id) : '');
    setEmployeeId(control?.options?.employee_id ? String(control.options.employee_id) : '');
    setProjectId(control?.options?.project_id ? String(control.options.project_id) : '');
    setProductId(control?.options?.product_id ? String(control.options.product_id) : '');
    setCategoryId(control?.options?.category_id ? String(control.options.category_id) : '');
    setProductQuery(''); setCategoryQuery(''); setProducts([]); setCategories([]);
    setCatalog(null);
    setModal('control');
  }

  function odooOptions(rows: Array<{id: number; name: string}> | undefined, current: string) {
    const exists = rows?.some(row => String(row.id) === current);
    return <>{current && !exists && <option value={current}>Selección actual (ID {current})</option>}
      {(rows ?? []).map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</>;
  }

  function handleControlImage(file: File | null) {
    setControlImageError('');
    if (!file) {
      return;
    }
    if (!file.type.startsWith('image/')) {
      setControlImageError('Selecciona una imagen válida.');
      return;
    }
    if (file.size > 600 * 1024) {
      setControlImageError('La imagen no debe superar 600 KB.');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      if (!result) {
        setControlImageError('No se pudo leer la imagen.');
        return;
      }
      setControlImageData(result);
    };
    reader.onerror = () => setControlImageError('No se pudo leer la imagen.');
    reader.readAsDataURL(file);
  }

  const refreshData = useCallback(async (items: Control[]) => {
    if (items.length === 0) return;
    const generation = pollGeneration.current;
    const results = await Promise.all(items.map(c => Promise.all([
      api<MetricsEnvelope>(`/controls/${c.id}/metrics`),
      api<SyncStatus>(`/controls/${c.id}/sync-status`)]).then(([m, s]) => ({id: c.id, m, s})).catch(() => null)));
    // Polling does not replace unchanged React state every 12 seconds. Besides avoiding
    // needless renders, this rejects responses older than the latest Odoo snapshot.
    if (generation !== pollGeneration.current) return;
    setMetrics(prev => mergeMetrics(prev, results));
    setStatuses(prev => mergeStatuses(prev, results));
  }, []);
  useEffect(() => {
    // A card list change (or logout) invalidates in-flight requests from the old view.
    ++pollGeneration.current;
    if (!me) return;
    void refreshData(controls);
    const timer = setInterval(() => void refreshData(controls), 12000);
    return () => {++pollGeneration.current; clearInterval(timer);};
  }, [me, controls, refreshData]);
  const refreshUnread = useCallback(async () => {
    try { const data = await api<{unacknowledged_total: number}>('/alerts'); setUnreadAlerts(data.unacknowledged_total); }
    catch { /* No extra toast if a session expires. */ }
  }, []);
  useEffect(() => {if (!me) return; void refreshUnread(); const t = setInterval(refreshUnread, 15000); return () => clearInterval(t);}, [me, refreshUnread]);

  async function authenticate(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const payload = authMode === 'login' ? {username, password} : {username, password, display_name: displayName, invite_code: inviteCode};
      const person = await api<Person>(`/auth/${authMode === 'login' ? 'login' : 'register'}`, {method: 'POST', body: JSON.stringify(payload)});
      setMe(person); setPassword(''); setAuthChecked(true); await load();
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function logout() {
    try {await api('/auth/logout', {method: 'POST'});} catch {}
    ++pollGeneration.current;
    setMe(null); setCommerceChannels({}); setControls([]); setSources([]); setMetrics({}); setStatuses({}); setSelected(null); setUnreadAlerts(0);
  }
  async function createConnection(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {await api('/odoo-connections', {method: 'POST', body: JSON.stringify(connectionForm)});
      setModal(null); setConnectionForm(blankConnection); await load(); setScreen('connections');
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function testSource(id: string) {
    setBusy(true); setError(null);
    try {const res = await api<{accessible_company_ids: number[]}>(`/odoo-connections/${id}/test`, {method: 'POST'});
      window.alert(`Conexión válida. Compañías accesibles: ${res.accessible_company_ids.join(', ')}`);
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function saveControl(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const options: Record<string, number> = {};
      if (kind === 'remote_work' && userId) options.assignee_user_id = Number(userId);
      if (kind === 'remote_work' && employeeId) options.employee_id = Number(employeeId);
      if (kind !== 'ecommerce' && projectId) options.project_id = Number(projectId);
      if (kind === 'ecommerce' && productId) options.product_id = Number(productId);
      if (kind === 'ecommerce' && categoryId) options.category_id = Number(categoryId);
      const payload = {title, kind, connection_id: connectionId, company_id: companyId ? Number(companyId) : null, options, image_data: controlImageData || null};
      const original = controls.find(c => c.id === editingId);
      const previousOptions = original?.options || {};
      const optionsChanged = Object.keys(options).length !== Object.keys(previousOptions).length ||
        Object.entries(options).some(([key, value]) => previousOptions[key] !== value);
      const configChanged = !!original && (original.kind !== kind || original.connection_id !== connectionId ||
        original.company_id !== payload.company_id || optionsChanged);
      if (configChanged && !window.confirm('Cambiar el origen, el tipo o los filtros reiniciará los datos históricos de esta tarjeta. ¿Continuar?')) return;
      const saved = await api<Control>(editingId ? `/controls/${editingId}` : '/controls', {
        method: editingId ? 'PATCH' : 'POST', body: JSON.stringify(payload),
      });
      if (configChanged) {
        ++pollGeneration.current;
        setMetrics(previous => {const next = {...previous}; delete next[saved.id]; return next;});
        setStatuses(previous => {const next = {...previous}; delete next[saved.id]; return next;});
      }
      setModal(null); setEditingId(null); setControlImageData(''); setControlImageError(''); await load(); setSelected(saved.id); setScreen('overview');
    } catch(e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function duplicateControl(id: string) {
    setBusy(true); setError(null);
    try {
      const copied = await api<Control>(`/controls/${id}/duplicate`, {method: 'POST'});
      await load(); setSelected(copied.id); setScreen('overview');
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function moveControl(id: string, direction: -1 | 1) {
    if (busy) return;
    const ids = controls.map(c => c.id);
    const index = ids.indexOf(id), next = index + direction;
    if (index < 0 || next < 0 || next >= ids.length) return;
    [ids[index], ids[next]] = [ids[next], ids[index]];
    setBusy(true); setError(null);
    try {const reordered = await api<Control[]>('/controls/order', {method: 'PUT', body: JSON.stringify({ids})});
      setControls(reordered);
    } catch (e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  async function sync(id: string) {setError(null); try {await api(`/controls/${id}/sync`, {method: 'POST'});
    const s = await api<SyncStatus>(`/controls/${id}/sync-status`); setStatuses(p => ({...p, [id]: s}));
  } catch (e) {setError((e as Error).message);}}
  async function removeControl(id: string) {if (!window.confirm('¿Eliminar esta tarjeta y su histórico almacenado?')) return;
    try {await api(`/controls/${id}`, {method: 'DELETE'}); setSelected(null); await load();} catch(e) {setError((e as Error).message);}}
  async function removeSource(id: string) {if (!window.confirm('¿Eliminar esta conexión?')) return;
    try {await api(`/odoo-connections/${id}`, {method: 'DELETE'}); await load();} catch(e) {setError((e as Error).message);}}
  const active = controls.find(c => c.id === selected);
  const latest = active ? metrics[active.id] : null;
  const commerceChannel: CommerceChannel = active ? (commerceChannels[active.id] || 'all') : 'all';
  const commerceView = active?.kind === 'ecommerce' ? latest?.metrics?.commerce?.channel_views?.[commerceChannel] : undefined;
  const visibleCards = commerceView?.cards || latest?.metrics?.cards || [];
  const visibleSeries = commerceView?.series || latest?.metrics?.series || [];
  const hasData = controls.filter(c => metrics[c.id]?.metrics).length;
  const filtered = useMemo(() => controls, [controls]);

  if (!authChecked) return <div className="loading-screen"><Activity size={28}/> Abriendo Plataforma de Control...</div>;
  if (!me) return <main className="auth-page"><div className="auth-brand"><div className="brand-mark"><Activity size={24}/></div><span>PLATAFORMA <b>CONTROL</b></span></div><div className="auth-panel">
    <div className="auth-copy"><div className="eyebrow"><span className="eyebrow-dot"/> TU CENTRO DE OPERACIONES</div><h1>Claridad para<br/><em>cada decisión.</em></h1><p>Tus proyectos, ventas y operaciones conectados en un mismo espacio. Datos reales, sin modificar Odoo.</p>
      <div className="auth-features"><div><ShieldCheck size={18}/> Consulta segura de Odoo</div><div><LayoutDashboard size={18}/> Tarjetas a medida</div><div><LockKeyhole size={18}/> Espacio personal y protegido</div></div>
    </div>
    <form className="login-card" onSubmit={authenticate}><div className="mini-icon"><LockKeyhole size={20}/></div><h2>{authMode === 'login' ? 'Bienvenido de nuevo' : 'Crear una cuenta'}</h2><p>{authMode === 'login' ? 'Inicia sesión para acceder a tu panel.' : 'Se necesita el código de invitación del administrador.'}</p>
      {authMode === 'register' && <label>Nombre completo<input name="register-display-name" autoComplete="name" required value={displayName} onChange={e => setDisplayName(e.target.value)} placeholder="Tu nombre"/></label>}
      <label>Usuario (alias, DNI o correo)<input name="register-username" type="text" required value={username} onChange={e => setUsername(e.target.value)} placeholder="MiAlias" autoComplete="username"/></label>
      <label>Contraseña<input name="register-password" type="password" required minLength={1} value={password} onChange={e => setPassword(e.target.value)} autoComplete={authMode === 'login' ? 'current-password' : 'new-password'} placeholder="••••••••••••"/></label>
      {authMode === 'register' && <label>Código de invitación<input name="register-invite-code" required value={inviteCode} onChange={e => setInviteCode(e.target.value)} placeholder="Código" /></label>}
      {error && <div className="form-error">{error}</div>}
      <button disabled={busy} className="button primary full" type="submit">{busy ? 'Validando...' : authMode === 'login' ? 'Entrar al panel' : 'Crear cuenta'} <ArrowRight size={17}/></button>
      <button type="button" className="text-button centered" onClick={() => {setAuthMode(authMode === 'login' ? 'register' : 'login'); setError(null);}}>{authMode === 'login' ? '¿Tienes invitación? Crear cuenta' : 'Ya tengo una cuenta'}</button>
    </form>
  </div><div className="auth-footer">Plataforma de Control</div></main>;

  return <div className="shell"><aside className={`sidebar ${mobileNav ? 'show' : ''}`}>
    <div className="side-brand"><div className="brand-mark"><Activity size={19}/></div><span>CONTROL<span className="brand-small">PLATFORM</span></span><button className="close-mobile" onClick={() => setMobileNav(false)}><X size={20}/></button></div>
    <div className="sidebar-heading">ESPACIO DE TRABAJO</div>
    <nav className="nav-links">
      <button className={screen === 'overview' ? 'active' : ''} onClick={() => {setScreen('overview'); setMobileNav(false);}}><LayoutDashboard size={18}/> Resumen general <span className="nav-count">{controls.length}</span></button>
      <button className={screen === 'calendars' ? 'active' : ''} onClick={() => {setScreen('calendars'); setSelected(null); setMobileNav(false);}}><CalendarDays size={18}/> Calendarios</button>
      <button className={screen === 'alerts' ? 'active' : ''} onClick={() => {setScreen('alerts'); setSelected(null); setMobileNav(false);}}><BellRing size={18}/> Avisos <span className="nav-count">{unreadAlerts}</span></button>
      <button className={screen === 'connections' ? 'active' : ''} onClick={() => {setScreen('connections'); setSelected(null); setMobileNav(false);}}><Database size={18}/> Conexiones</button>
      <button className={screen === 'settings' ? 'active' : ''} onClick={() => {setScreen('settings'); setSelected(null); setMobileNav(false);}}><Settings2 size={18}/> Configuración</button>
    </nav>
    <div className="sidebar-heading second">MIS CONTROLES</div>
    <div className="side-controls">{controls.map(c => <button key={c.id} className={selected === c.id && screen === 'overview' ? 'side-control current' : 'side-control'} onClick={() => {setSelected(c.id); setScreen('overview'); setMobileNav(false);}}><span className={`side-dot ${c.kind}`}/><span>{c.title}</span></button>)}
      <button className="add-text" onClick={() => openControlEditor()}><Plus size={15}/> Añadir control</button></div>
    <div className="sidebar-bottom"><div className="sidebar-source"><span className="online-dot"/> SISTEMA OPERATIVO</div><button className="user-row" onClick={() => setScreen('settings')}><div className="avatar">{me.display_name.slice(0, 1).toUpperCase()}</div><span><b>{me.display_name}</b><small>{me.username}</small></span><ArrowRight size={16}/></button></div>
  </aside><main className="main-pane"><div className="topbar"><button className="mobile-menu" onClick={() => setMobileNav(true)}><Menu size={21}/></button><div className="crumb">Mi espacio <span>/</span> <strong>{screen === 'overview' ? (active?.title || 'Resumen general') : screen === 'connections' ? 'Conexiones' : screen === 'alerts' ? 'Avisos' : screen === 'calendars' ? 'Calendarios' : 'Configuración'}</strong></div><div className="topbar-right"><div className="tiny-avatar">{me.display_name.slice(0, 1).toUpperCase()}</div></div></div>
  <div className="page-content" data-screen={screen} data-active-control={screen === 'overview' ? active?.id || '' : ''}>
  {screen === 'overview' && !active && <>
    <div className="page-head"><div><div className="eyebrow navy">TU CENTRO DE CONTROL</div><h1>Todo bajo control<span className="period">.</span></h1><p>Bienvenido, {me.display_name}. Organiza tus indicadores y mantén la visión completa de tu actividad.</p></div><button className="button primary" onClick={() => openControlEditor()}><Plus size={17}/> Nuevo control</button></div>
    <div className="stat-strip"><div><span>CONTROLES ACTIVOS</span><b>{controls.length.toString().padStart(2, '0')}</b><small>Tarjetas configuradas</small></div><div><span>FUENTES CONECTADAS</span><b>{sources.length.toString().padStart(2, '0')}</b><small>Instancias Odoo</small></div><div><span>CON DATOS SINCRONIZADOS</span><b>{hasData.toString().padStart(2, '0')}</b><small>Lecturas disponibles</small></div><div><span>ACCESO</span><b>Seguro</b><small>Datos consultados sin modificar Odoo</small></div></div>
    <div className="section-heading"><div><h2>Mis paneles</h2><p>Elige un control para explorar sus métricas.</p></div><span className="section-counter">{controls.length} {controls.length === 1 ? 'panel' : 'paneles'}</span></div>
    {!controls.length ? <div className="empty-state"><div className="empty-illustration"><LayoutDashboard size={35}/></div><h3>Un espacio listo para organizar</h3><p>Empieza creando una conexión con Odoo y después añade tu primera tarjeta de control.</p><button className="button primary" onClick={() => {setScreen('connections'); setModal('connection');}}><Plus size={16}/> Crear conexión</button></div> : <div className="control-grid">{filtered.map(c => {const data = metrics[c.id], status = statuses[c.id], first = data?.metrics?.cards.slice(0, 2) || []; return <div key={c.id} className="control-tile"><button className="control-card" onClick={() => setSelected(c.id)}><div className="control-card-top"><div className={`control-media ${c.kind}`}>{c.image_data ? <img src={c.image_data} alt="" /> : <div className={`control-icon ${c.kind}`}><IconControl kind={c.kind}/></div>}</div><div className="control-arrow"><ArrowRight size={18}/></div></div><div className="control-type">{kindLabel(c.kind)}</div><h3>{c.title}</h3><div className="control-values">{first.length ? first.map(k => <div key={k.code}><strong>{pretty(k.value)}</strong><small>{k.label}</small></div>) : <span>Sin datos todavía</span>}</div><div className="control-foot"><span className={`status-dot ${status?.state || ''}`}/>{status?.state === 'done' ? 'Sincronizado' : status?.state === 'error' ? 'Error de conexión' : status?.state === 'running' ? 'Sincronizando' : 'Pendiente'} <span className="control-next"><ArrowRight size={16}/></span></div></button><div className="tile-actions">
      <button title="Editar tarjeta" aria-label={`Editar ${c.title}`} disabled={busy} onClick={() => openControlEditor(c)}><Pencil size={15}/></button>
      <button title="Duplicar tarjeta" aria-label={`Duplicar ${c.title}`} disabled={busy} onClick={() => duplicateControl(c.id)}><Copy size={15}/></button>
      <button title="Subir tarjeta" aria-label={`Subir ${c.title}`} disabled={busy || controls[0].id === c.id} onClick={() => moveControl(c.id, -1)}><ArrowUp size={15}/></button>
      <button title="Bajar tarjeta" aria-label={`Bajar ${c.title}`} disabled={busy || controls[controls.length - 1].id === c.id} onClick={() => moveControl(c.id, 1)}><ArrowDown size={15}/></button>
    </div></div>;})}</div>}
  </>}
  {screen === 'overview' && active && <section key={active.id} className="control-detail-root" data-control-id={active.id} data-control-kind={active.kind}>
    <button className="back-button" onClick={() => setSelected(null)}><ArrowLeft size={16}/> Volver a mis paneles</button>
    <div className="page-head detail-head"><div className="detail-title-block"><div className={`detail-control-media ${active.kind}`}>{active.image_data ? <img src={active.image_data} alt="" /> : <div className={`control-icon ${active.kind}`}><IconControl kind={active.kind} size={24}/></div>}</div><div><div className="eyebrow navy">{kindLabel(active.kind).toUpperCase()} · CONTROL PERSONALIZADO</div><h1>{active.title}</h1></div></div><div className="head-buttons"><button className="button secondary" disabled={busy} onClick={() => openControlEditor(active)} title="Editar tarjeta"><Pencil size={16}/> Editar</button><button className="button secondary" disabled={busy} onClick={() => duplicateControl(active.id)} title="Duplicar tarjeta"><Copy size={16}/> Duplicar</button><button className="button secondary" onClick={() => removeControl(active.id)} title="Eliminar tarjeta"><Trash2 size={16}/></button><button className="button primary" onClick={() => sync(active.id)}><RefreshCcw size={16}/> Sincronizar</button></div></div>
    <div className="sync-info"><span className={`status-dot ${statuses[active.id]?.state || ''}`}/>{statuses[active.id]?.state === 'running' ? 'Sincronización en curso' : statuses[active.id]?.state === 'pending' ? 'Sincronización pendiente' : statuses[active.id]?.state === 'error' ? `Error de sincronización (${statuses[active.id]?.error_code || 'consulta'})` : latest?.metrics ? 'Datos disponibles' : 'Sin sincronizar'}<span className="sync-sep">·</span>Última lectura: {dateFmt(latest?.observed_at ?? null)} {latest?.metrics?.complete === false && <b>· Cobertura incompleta</b>}</div>
    {!latest?.metrics ? <div className="empty-state compact"><div className="empty-illustration"><CloudDownload size={33}/></div><h3>Esperando primeros datos</h3><p>La sincronización se ejecuta en el worker. La pantalla se actualiza automáticamente.</p><button className="button secondary" onClick={() => sync(active.id)}><RefreshCcw size={16}/> Reintentar sincronización</button></div> : <>
      <div className="global-panel-heading"><h2 className="subpanel-title">{active.kind === 'installations' ? 'Situación actual de instalaciones' : active.kind === 'ecommerce' ? 'Resumen comercial del período' : 'Acumulado global'}</h2>{active.kind !== 'installations' && <a className="button secondary" href={`/api/v1/controls/${active.id}/export${active.kind === 'ecommerce' ? `?channel=${commerceChannel}` : ''}`} download><Download size={16}/> Exportar CSV</a>}</div>
      {active.kind === 'ecommerce' && latest?.metrics?.commerce?.period_from &&
        <div className="commerce-period-info" role="status">
          <b>Últimos {latest.metrics.commerce.period_months} meses</b> · Desde {latest.metrics.commerce.period_from} · {latest.metrics.commerce.orders_analyzed} pedidos analizados (máximo {latest.metrics.commerce.max_orders}).
          {latest.metrics.commerce.orders_truncated && <span className="commerce-period-warning"> Cobertura parcial: se muestran los más recientes, no el total de todo el período.</span>}
          {latest.metrics.commerce.lines_truncated && <span className="commerce-period-warning"> Límite de {latest.metrics.commerce.max_lines} líneas superado: rankings y unidades no disponibles.</span>}
        </div>}
      {active.kind === 'ecommerce' && <div className="commerce-global-filter"><label htmlFor="ecommerce-channel-filter">Canal comercial</label>
        <select id="ecommerce-channel-filter" value={commerceChannel} disabled={!latest.metrics.commerce?.channel_views}
          onChange={event => setCommerceChannels(previous => ({...previous, [active.id]: event.target.value as CommerceChannel}))}>
          <option value="all">Manuales + eCommerce</option><option value="manual">Solo manuales</option><option value="web">Solo eCommerce</option>
        </select>
        <span>Este filtro se aplica a indicadores, ticket medio, rankings, evolución mensual y análisis temporal.</span>
        {!latest.metrics.commerce?.channel_views && <span>Sincroniza esta tarjeta para activar el filtro global.</span>}
      </div>}
      <div className="metric-grid">{visibleCards.filter(m => !(active.kind === 'installations' && ['archived_projects', 'purchase_conflicts'].includes(m.code))).map(m => <div className="metric-card" key={m.code}><div className="metric-top"><span>{m.label}</span><div className="metric-indicator"><Activity size={15}/></div></div><b>{pretty(m.value)}</b><div className="metric-bottom">{m.unit.startsWith('moneda ID') ? 'Actualiza datos' : m.unit} {m.provisional && <span className="provisional">Estimado</span>}</div></div>)}</div>
      {active.kind === 'ecommerce' && <CommercePanel data={latest.metrics.commerce} channel={commerceChannel}/>}
      {active.kind !== 'installations' && <div className="chart-card"><div className="section-heading"><div><h2>Histórico global por mes</h2><p>{active.kind === 'ecommerce' ? 'Pedidos confirmados, por fecha de pedido' : 'Partes registrados, horas candidatas'}</p></div><div className="chart-legend">{active.kind === 'ecommerce' ? <><span><i className="legend-web"/> Web</span><span><i className="legend-manual"/> Manual</span></> : <span><i className="legend-manual"/> Horas</span>}</div></div><Trend series={visibleSeries} kind={active.kind}/></div>}
      {active.kind === 'installations' && <InstallationsTable
        // A fresh Odoo snapshot must replace the previous table instance, not reconcile
        // hundreds of rows into an instance tied only to the card ID. A status-only poll
        // keeps the same key, so it does not disturb the user's current view.
        key={`${active.id}:${latest.observed_at ?? 'sin-fecha'}`}
        controlId={active.id}
        details={latest.metrics.details}
        odooUrl={sources.find(s => s.id === active.connection_id)?.url}
      />}
      {active.kind !== 'installations' && <TemporalPanel key={`${active.id}:${active.kind}`} controlId={active.id} kind={active.kind} snapshotTime={latest.observed_at} onSync={() => sync(active.id)} channel={commerceChannel}/>}
      <HistoryPanel key={`history:${active.id}`} controlId={active.id} snapshotTime={latest.observed_at} cards={visibleCards} channel={commerceChannel}/>
      <AlertPanel key={active.id} controlId={active.id} kind={active.kind} snapshotTime={latest.observed_at}/>
    </>}
  </section>}
  {screen === 'calendars' && <CalendarWorkspace/>}
  {screen === 'alerts' && <AlertInbox openControl={cid => {setSelected(cid);setScreen('overview');}} notifyCount={setUnreadAlerts}/>}
  {screen === 'connections' && <><div className="page-head"><div><div className="eyebrow navy">INTEGRACIONES</div><h1>Conexiones Odoo<span className="period">.</span></h1><p>Gestiona las fuentes de datos de tus tarjetas. Cada conexión pertenece a tu cuenta.</p></div><button className="button primary" onClick={() => {setConnectionForm(blankConnection); setModal('connection');}}><Plus size={17}/> Añadir conexión</button></div><div className="connection-list">{sources.length ? sources.map(s => <div className="connection-item" key={s.id}><div className="connection-logo"><Database size={20}/></div><div className="connection-main"><h3>{s.alias}</h3><p>{s.url} · BD: {s.database} · Usuario: {s.login}</p></div><div className="connection-actions"><button className="button secondary" disabled={busy} onClick={() => testSource(s.id)}><Activity size={16}/> Probar</button><button className="button icon-danger" onClick={() => removeSource(s.id)} aria-label="Borrar conexión"><Trash2 size={17}/></button></div></div>) : <div className="empty-state"><Database size={35}/><h3>No tienes conexiones todavía</h3><p>Crea una conexión privada antes de configurar tu primer control.</p></div>}</div><div className="info-banner"><div className="info-icon"><ShieldCheck size={20}/></div><div><strong>Credenciales protegidas</strong><p>Las contraseñas de Odoo se cifran en el backend y nunca se devuelven al navegador. Configura HTTPS o una conexión mediante túnel antes de usar cuentas reales.</p></div></div></>}
  {screen === 'settings' && <><div className="page-head"><div><div className="eyebrow navy">PREFERENCIAS</div><h1>Mi cuenta<span className="period">.</span></h1><p>Tu perfil y la política de acceso de la plataforma.</p></div></div><div className="profile-card"><div className="profile-avatar">{me.display_name.slice(0, 1).toUpperCase()}</div><div><h2>{me.display_name}</h2><p>{me.username}</p><span className="pill green">Cuenta personal</span></div></div><div className="settings-panel"><div><ShieldCheck size={20}/><div><h3>Aislamiento por usuario</h3><p>Solo puedes ver y modificar tus conexiones, tarjetas y métricas.</p></div></div><div><LockKeyhole size={20}/><div><h3>Conexión de solo lectura</h3><p>Consultamos la información de Odoo sin modificar sus registros.</p></div></div><div><Clock3 size={20}/><div><h3>Zona horaria</h3><p>Europe/Madrid · La fecha de sincronización se muestra en hora local.</p></div></div></div><NotificationSettings/><button className="button secondary logout-button" onClick={logout}><LogOut size={17}/> Cerrar sesión</button></>}
  </div></main>
  {modal && <div className="modal-backdrop" onMouseDown={e => {if (e.target === e.currentTarget) setModal(null);}}><div className="modal-panel" role="dialog" aria-modal="true" aria-label={modal === 'connection' ? 'Crear conexión' : editingId ? 'Editar control' : 'Crear control'}><div className="modal-header"><div><div className="eyebrow navy">{modal === 'connection' ? 'NUEVO ORIGEN' : editingId ? 'EDITAR PANEL' : 'NUEVO PANEL'}</div><h2>{modal === 'connection' ? 'Conectar Odoo' : editingId ? 'Editar control' : 'Crear un control'}</h2></div><button onClick={() => setModal(null)}><X size={20}/></button></div>
    {modal === 'connection' ? <form onSubmit={createConnection} className="modal-form"><label>Nombre de la conexión<input name="connection-alias" required placeholder="Ej. E-Commerce OSE" value={connectionForm.alias} onChange={e => setConnectionForm(p => ({...p, alias: e.target.value}))}/></label><label>URL de Odoo<input name="connection-url" required type="url" placeholder="https://odoo.empresa.es" value={connectionForm.url} onChange={e => setConnectionForm(p => ({...p, url: e.target.value}))}/></label><div className="form-columns"><label>Base de datos<input name="connection-database" required placeholder="odoo0" value={connectionForm.database} onChange={e => setConnectionForm(p => ({...p, database: e.target.value}))}/></label><label>Usuario de integración<input name="connection-login" required placeholder="usuario_lectura" value={connectionForm.login} onChange={e => setConnectionForm(p => ({...p, login: e.target.value}))}/></label></div><label>Contraseña de Odoo<input name="connection-password" required type="password" autoComplete="new-password" value={connectionForm.password} onChange={e => setConnectionForm(p => ({...p, password: e.target.value}))}/></label><p className="form-note"><ShieldCheck size={15}/> Se cifra en el servidor. El host debe estar permitido por el administrador.</p><div className="modal-buttons"><button className="button secondary" type="button" onClick={() => setModal(null)}>Cancelar</button><button className="button primary" disabled={busy} type="submit">Guardar conexión <ArrowRight size={16}/></button></div></form>
      : <form onSubmit={saveControl} className="modal-form">
        <label>Nombre del control<input name="control-title" required maxLength={150} placeholder="Ej. Instalaciones · General" value={title} onChange={e => setTitle(e.target.value)}/></label>
        <label>Tipo de control<select name="control-kind" value={kind} onChange={e => {setKind(e.target.value as Control['kind']); setUserId(''); setEmployeeId(''); setProjectId(''); setProductId(''); setCategoryId('');}}>{kinds.map(k => <option key={k} value={k}>{kindLabel(k)}</option>)}</select></label>
        <label>Conexión de origen<select name="control-connection" value={connectionId} required onChange={e => {setConnectionId(e.target.value); setCompanyId(''); setUserId(''); setEmployeeId(''); setProjectId(''); setProductId(''); setCategoryId('');}}><option value="">Seleccionar conexión</option>{sources.map(s => <option key={s.id} value={s.id}>{s.alias} · {s.database}</option>)}</select></label>
        <label>Compañía Odoo<select name="control-company" value={companyId} disabled={catalogLoading} onChange={e => {setCompanyId(e.target.value); setUserId(''); setEmployeeId(''); setProjectId(''); setProductId(''); setCategoryId('');}}>
          <option value="">Predeterminada de la conexión</option>{odooOptions(catalog?.companies, companyId)}
        </select></label>
        {kind === 'ecommerce' && <div className="commerce-pickers">
          <label>Buscar producto<input name="control-product-query" type="search" placeholder="Buscar nombre en Odoo" value={productQuery} maxLength={80} onChange={e => setProductQuery(e.target.value)}/>
            <select name="control-product" value={productId} onChange={e => setProductId(e.target.value)}>
              <option value="">Todos los productos</option>{odooOptions(products, productId)}
            </select>
          </label>
          <label>Buscar categoría<input name="control-category-query" type="search" placeholder="Buscar categoría en Odoo" value={categoryQuery} maxLength={80} onChange={e => setCategoryQuery(e.target.value)}/>
            <select name="control-category" value={categoryId} onChange={e => setCategoryId(e.target.value)}>
              <option value="">Todas las categorías</option>{odooOptions(categories, categoryId)}
            </select>
          </label>
          <p className="form-note">Los filtros de producto y categoría se combinan (ambos deben cumplirse). La categoría incluye subcategorías. Los informes de facturación siempre son de la compañía completa.</p>
          {commerceLookupError && <p className="form-error">Selector de E-Commerce: {commerceLookupError}</p>}
        </div>}
        {kind !== 'ecommerce' && <label>Proyecto Odoo (opcional)<select name="control-project" value={projectId} disabled={catalogLoading} onChange={e => setProjectId(e.target.value)}>
          <option value="">Todos los proyectos accesibles</option>{odooOptions(catalog?.projects, projectId)}
        </select></label>}
        {kind === 'remote_work' && <div className="form-columns">
          <label>Usuario Odoo (tareas)<select name="control-user" value={userId} disabled={catalogLoading} onChange={e => setUserId(e.target.value)}><option value="">Todos los usuarios</option>{odooOptions(catalog?.users, userId)}</select></label>
          <label>Empleado Odoo (horas)<select name="control-employee" value={employeeId} disabled={catalogLoading} onChange={e => setEmployeeId(e.target.value)}><option value="">Todos los empleados</option>{odooOptions(catalog?.employees, employeeId)}</select></label>
        </div>}
        {catalogLoading && <p className="catalog-note">Consultando opciones permitidas en Odoo…</p>}
        {catalogError && <p className="form-error">No se pudieron cargar los selectores de Odoo: {catalogError}. Puedes conservar la selección actual o reintentar cambiando la conexión.</p>}
        {!!catalog?.warnings.length && <p className="catalog-note">Sin permiso para consultar: {catalog.warnings.map(v => (({users: 'usuarios', employees: 'empleados', projects: 'proyectos', companies: 'compañías'} as Record<string, string>)[v] || v)).join(', ')}. Los demás selectores siguen disponibles.</p>}
        {!!catalog?.truncated.length && <p className="catalog-note">Algunos desplegables muestran solo los primeros 500 registros: {catalog.truncated.join(', ')}.</p>}
        <label>Imagen del control (opcional)<input name="control-image" type="file" accept="image/*" onChange={e => handleControlImage(e.target.files?.[0] || null)}/></label>
        <p className="form-note"><CircleHelp size={15}/> Si subes una imagen se mostrará en Resumen general y en el detalle del control. En el menú izquierdo se mantiene el identificador por color e icono. Formatos recomendados: PNG o JPG, hasta 600 KB.</p>
        {controlImageError && <p className="form-error">{controlImageError}</p>}
        {controlImageData && <div className="control-image-preview"><img src={controlImageData} alt="Vista previa del control" /><button type="button" className="button secondary" onClick={() => {setControlImageData(''); setControlImageError('');}}>Quitar imagen</button></div>}
        {editingId && <p className="form-note"><CircleHelp size={15}/> Si cambias tipo, origen o filtros, se reinician las métricas anteriores para evitar mezclar datos. Si cambias el tipo, también se eliminan sus reglas de alerta anteriores.</p>}
        {!editingId && <p className="form-note"><CircleHelp size={15}/> Los selectores muestran únicamente los registros accesibles con las credenciales de esta conexión Odoo.</p>}
        <div className="modal-buttons"><button className="button secondary" type="button" onClick={() => setModal(null)}>Cancelar</button><button disabled={busy || !sources.length || catalogLoading} className="button primary" type="submit">{editingId ? 'Guardar cambios' : 'Crear y sincronizar'} <ArrowRight size={16}/></button></div>
        {!sources.length && <p className="form-error">Antes necesitas crear una conexión Odoo.</p>}
      </form>}
  </div></div>}
  <Message message={error} dismiss={() => setError(null)}/>
  </div>;
}
