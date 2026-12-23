'use client';
import {FormEvent, useCallback, useEffect, useMemo, useState} from 'react';
import {BellRing, Check, Plus, Trash2, AlertTriangle, ShieldCheck} from 'lucide-react';
import {api, Control, pretty, dateFmt} from '@/lib/api';

type Rule = {id: string; metric_code: string; operator: string; threshold: number; severity: string};
type Event = {id: string; rule_id: string; metric_code: string; operator: string; threshold: number;
  severity: string; observed_value: number; opened_at: string; resolved_at: string | null; acknowledged_at: string | null};
type RulesResponse = {available_metrics: Record<string,string>; rules: Rule[]};
type EventsResponse = {events: Event[]; unacknowledged_open: number};
const comparisons = [
  {value:'gt', label:'Mayor que (>)'}, {value:'gte', label:'Mayor o igual (≥)'},
  {value:'lt', label:'Menor que (<)'}, {value:'lte', label:'Menor o igual (≤)'}
];
const operatorText: Record<string,string> = {gt:'>', gte:'≥', lt:'<', lte:'≤'};
const severityText: Record<string,string> = {info:'Informativa', warning:'Atención', critical:'Importante'};

export function AlertPanel({controlId, kind, snapshotTime}: {controlId: string; kind: Control['kind']; snapshotTime: string | null}) {
  const [config, setConfig] = useState<RulesResponse | null>(null);
  const [history, setHistory] = useState<EventsResponse | null>(null);
  const [metric, setMetric] = useState('');
  const [operator, setOperator] = useState('gt');
  const [threshold, setThreshold] = useState('0');
  const [severity, setSeverity] = useState('warning');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const refresh = useCallback(async () => {
    try {
      const [rules, events] = await Promise.all([
        api<RulesResponse>(`/controls/${controlId}/alert-rules`),
        api<EventsResponse>(`/controls/${controlId}/alerts`)
      ]);
      setConfig(rules); setHistory(events);
    } catch (err) {setError((err as Error).message);}
  }, [controlId]);
  useEffect(() => {void refresh();}, [refresh, snapshotTime]);
  const availableMetrics = useMemo(() => Object.entries(config?.available_metrics || {})
    .filter(([code]) => !(kind === 'installations' && code === 'purchase_conflicts')), [config, kind]);
  useEffect(() => {if (config && !availableMetrics.some(([code]) => code === metric)) {
    setMetric(availableMetrics[0]?.[0] || '');
  }}, [config, metric, availableMetrics]);

  const rows = useMemo(() => [...(history?.events || [])].sort((a,b) => {
    const av = a.resolved_at === null ? 1 : 0;
    const bv = b.resolved_at === null ? 1 : 0;
    return bv - av || b.opened_at.localeCompare(a.opened_at);
  }), [history]);
  async function addRule(e: FormEvent) {
    e.preventDefault(); setError(''); setBusy(true);
    try {
      if (threshold.trim() === '' || !Number.isFinite(Number(threshold))) throw new Error('Indica un umbral numérico');
      await api(`/controls/${controlId}/alert-rules`, {method:'POST', body:JSON.stringify({
        metric_code:metric, operator, threshold:Number(threshold), severity
      })});
      await refresh();
    } catch(err) {setError((err as Error).message);} finally {setBusy(false);}
  }
  async function removeRule(id: string) {
    if (!window.confirm('¿Eliminar esta regla y su historial de avisos?')) return;
    setBusy(true); setError('');
    try {await api(`/controls/${controlId}/alert-rules/${id}`, {method:'DELETE'}); await refresh();}
    catch(err) {setError((err as Error).message);} finally {setBusy(false);}
  }
  async function acknowledge(id: string) {
    setBusy(true); setError('');
    try {await api(`/controls/${controlId}/alerts/${id}/acknowledge`, {method:'POST'}); await refresh();}
    catch(err) {setError((err as Error).message);} finally {setBusy(false);}
  }
  return <section className="alerts-panel">
    <div className="section-heading alerts-heading">
      <div><h2><BellRing size={20}/> Alertas personalizadas</h2><p>Recibe avisos cuando se cumplan las condiciones que configures.</p></div>
      <div className="alerts-pill">{history?.unacknowledged_open || 0} aviso(s) pendientes</div>
    </div>
    <form className="alert-rule-form" onSubmit={addRule}>
      <label>Indicador
        <select name="alert-metric" value={metric} onChange={e=>setMetric(e.target.value)} required>
          {availableMetrics.map(([code,label])=><option key={code} value={code}>{label}</option>)}
        </select>
      </label>
      <label>Condición
        <select name="alert-operator" value={operator} onChange={e=>setOperator(e.target.value)}>{comparisons.map(o=><option key={o.value} value={o.value}>{o.label}</option>)}</select>
      </label>
      <label>Umbral
        <input name="alert-threshold" type="number" required step="any" min={0} max={1000000000} value={threshold} onChange={e=>setThreshold(e.target.value)}/>
      </label>
      <label>Importancia
        <select name="alert-severity" value={severity} onChange={e=>setSeverity(e.target.value)}>{Object.entries(severityText).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
      </label>
      <button type="submit" className="button primary" disabled={!config || !metric || !availableMetrics.some(([code]) => code === metric) || busy}><Plus size={16}/> Añadir regla</button>
    </form>
    {error && <p className="alert-error" role="alert">{error}</p>}
    <div className="alert-rules-list">
      {config?.rules.length ? config.rules.map(rule=><div className="alert-rule-line" key={rule.id}>
        <span className={`severity-dot ${rule.severity}`} aria-hidden="true"/>
        <span><strong>{config.available_metrics[rule.metric_code] || rule.metric_code}</strong> {operatorText[rule.operator]} {pretty(rule.threshold)} <small>· {severityText[rule.severity]}</small></span>
        <button type="button" title="Eliminar regla" aria-label="Eliminar regla" disabled={busy} onClick={()=>removeRule(rule.id)}><Trash2 size={16}/></button>
      </div>) : <p className="alert-empty"><ShieldCheck size={16}/> Sin reglas configuradas. Crea la primera para activar avisos.</p>}
    </div>
    <h3 className="alert-history-title">Historial de avisos</h3>
    {rows.length ? <div className="alert-events">{rows.slice(0, 30).map(ev=><div className={`alert-event ${ev.resolved_at ? 'resolved' : ev.severity}`} key={ev.id}>
      <AlertTriangle size={18}/><div><b>{config?.available_metrics[ev.metric_code] || ev.metric_code}: {pretty(ev.observed_value)}</b>
        <p>Regla {operatorText[ev.operator]} {pretty(ev.threshold)} · {ev.resolved_at ? 'Resuelta' : 'Activa'} · Detectada {dateFmt(ev.opened_at)}</p></div>
      {!ev.acknowledged_at ? <button type="button" className="button secondary" disabled={busy} onClick={()=>acknowledge(ev.id)}><Check size={15}/> Marcar vista</button> : <span className="alert-acknowledged">Vista</span>}
    </div>)}</div> : <p className="alert-empty">No se han detectado avisos con las reglas actuales.</p>}
  </section>;
}
