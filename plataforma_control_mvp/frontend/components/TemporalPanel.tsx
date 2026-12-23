'use client';
import {useEffect, useMemo, useState} from 'react';
import {CalendarDays, RefreshCcw} from 'lucide-react';
import {api, pretty} from '@/lib/api';
import type {CommerceChannel as Channel} from '@/lib/api';
import {currentTemporalState, temporalRequestKey} from '@/lib/temporalIdentity';

type Kind = 'ecommerce' | 'remote_work';
type WindowResult = {
  start: string; end: string;
  totals: Record<string, number>;
  order_values: Array<{currency_id: string; symbol: string; amount_untaxed: number}>;
  units?: number;
  finance?: {scope: string; by_currency: Array<{currency_id: string; symbol: string; invoiced: number; refunded: number; paid_count: number; invoice_count: number}>};
  series: Array<{date: string; web?: number; manual?: number; hours_candidate?: number; parts?: number}>;
};
type Result = {
  available: boolean; reason?: string; message?: string; kind?: Kind;
  current?: WindowResult; previous?: WindowResult;
  variation_percent?: Record<string, number | null>;
  notes?: string[]; compare?: string; complete?: boolean;
};
type Preset = 'last30' | 'this_month' | 'previous_month' | 'this_year' | 'custom';
type Compare = 'previous' | 'year' | 'none';

function madridToday() {
  const pieces = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(new Date());
  const val = (type: string) => pieces.find(p => p.type === type)?.value || '';
  return `${val('year')}-${val('month')}-${val('day')}`;
}
function iso(date: Date) {return date.toISOString().slice(0, 10);}
function parse(ymd: string) {return new Date(`${ymd}T00:00:00Z`);}
function addDays(ymd: string, amount: number) {
  const d = parse(ymd); d.setUTCDate(d.getUTCDate() + amount); return iso(d);
}
function presetRange(preset: Exclude<Preset, 'custom'>) {
  const today = madridToday(); const y = Number(today.slice(0, 4)); const m = Number(today.slice(5, 7));
  if (preset === 'last30') return [addDays(today, -29), today] as const;
  if (preset === 'this_month') return [`${today.slice(0, 7)}-01`, today] as const;
  if (preset === 'this_year') return [`${y}-01-01`, today] as const;
  const previous = new Date(Date.UTC(y, m - 2, 1));
  return [iso(previous), iso(new Date(Date.UTC(y, m - 1, 0)))] as const;
}
function formatShort(day: string) {return new Intl.DateTimeFormat('es-ES', {day: 'numeric', month: 'short', timeZone: 'UTC'}).format(parse(day));}
function delta(value: number | null | undefined) {
  return value === null || value === undefined ? 'Sin base comparable' : `${value > 0 ? '+' : ''}${pretty(value)} %`;
}
function formatRange(start: string, end: string) {return `${formatShort(start)} – ${formatShort(end)}`;}

function TrendComparison({current, previous, kind}: {current: WindowResult; previous?: WindowResult; kind: Kind}) {
  const buckets = useMemo(() => {
    const count = Math.round((parse(current.end).getTime() - parse(current.start).getTime()) / 86400000) + 1;
    const perBucket = Math.max(1, Math.ceil(count / 12));
    const currentMap = new Map(current.series.map(x => [x.date, x]));
    const previousMap = new Map((previous?.series || []).map(x => [x.date, x]));
    const val = (row: WindowResult['series'][number] | undefined) => kind === 'ecommerce'
      ? Number(row?.web || 0) + Number(row?.manual || 0) : Number(row?.hours_candidate || 0);
    const result: Array<{key: string; label: string; current: number; previous: number}> = [];
    for (let n = 0; n < count; n += perBucket) {
      let now = 0; let prev = 0;
      for (let i = n; i < Math.min(n + perBucket, count); i++) {
        now += val(currentMap.get(addDays(current.start, i)));
        if (previous) prev += val(previousMap.get(addDays(previous.start, i)));
      }
      const first = addDays(current.start, n);
      const last = addDays(current.start, Math.min(n + perBucket, count) - 1);
      result.push({key: first, label: first === last ? formatShort(first) : `${formatShort(first)}–${formatShort(last)}`, current: now, previous: prev});
    }
    return result;
  }, [current, previous, kind]);
  const maximum = Math.max(1, ...buckets.flatMap(b => [b.current, b.previous]));
  const unit = kind === 'ecommerce' ? 'pedidos confirmados' : 'horas candidatas';
  return <div className="temporal-graph" role="img" aria-label={`Comparativa de ${unit} por intervalos de fecha`}>
    {buckets.map(bucket => <div key={bucket.key} className="temporal-graph-col">
      <div className="temporal-graph-bars">
        <span className="temporal-bar current" title={`${bucket.label}: ${pretty(bucket.current)} ${unit}`} style={{height: `${bucket.current ? Math.max(3, bucket.current / maximum * 100) : 0}%`}}/>
        {previous && <span className="temporal-bar prior" title={`Periodo comparable: ${pretty(bucket.previous)} ${unit}`} style={{height: `${bucket.previous ? Math.max(3, bucket.previous / maximum * 100) : 0}%`}}/>}
      </div><span className="temporal-graph-caption">{bucket.label}</span>
    </div>)}
  </div>;
}

export function TemporalPanel({controlId, kind, snapshotTime, onSync, channel = 'all'}: {
  controlId: string; kind: Kind; snapshotTime: string | null; onSync: () => void; channel?: Channel;
}) {
  const [preset, setPreset] = useState<Preset>('last30');
  const [range, setRange] = useState(() => presetRange('last30'));
  const [compare, setCompare] = useState<Compare>('previous');
  // Each response belongs to one card + one exact date/filter/snapshot selection.
  // Keeping its key makes outdated responses invisible *during the render* when filters
  // change, before React has had a chance to run the cleanup of the previous effect.
  type RequestState = {key: string; result: Result | null; loading: boolean; error: string | null};
  const [requestState, setRequestState] = useState<RequestState | null>(null);
  const [start, end] = range;
  const queryKey = temporalRequestKey(controlId, kind, snapshotTime, start, end, compare, channel);
  const validQuery = Boolean(snapshotTime && start && end && start <= end);
  const currentRequest = currentTemporalState(queryKey, requestState);
  const result = currentRequest?.result ?? null;
  const loading = validQuery && (currentRequest === null || currentRequest.loading);
  const error = currentRequest?.error ?? null;
  function choosePreset(next: Preset) {
    setPreset(next);
    if (next !== 'custom') setRange(presetRange(next));
  }
  useEffect(() => {
    if (!validQuery) {
      setRequestState({key: queryKey, result: null, loading: false, error: null});
      return;
    }
    const abort = new AbortController();
    // Drop old card/interval results, not only the loading indicator.
    setRequestState({key: queryKey, result: null, loading: true, error: null});
    const query = new URLSearchParams({start, end, compare, channel: kind === 'ecommerce' ? channel : 'all'});
    api<Result>(`/controls/${controlId}/period?${query}`, {signal: abort.signal})
      .then(value => {
        if (!abort.signal.aborted) setRequestState({key: queryKey, result: value, loading: false, error: null});
      })
      .catch(e => {
        if (!abort.signal.aborted) setRequestState({key: queryKey, result: null, loading: false, error: (e as Error).message});
      });
    // Also prevents slow responses from a previous card/filter being applied.
    return () => abort.abort();
  }, [queryKey, controlId, kind, start, end, compare, channel, validQuery]);
  const totals = result?.current?.totals;
  const primary = kind === 'ecommerce'
    ? [{code: 'total', label: 'Pedidos en el intervalo'}, {code: 'confirmed', label: 'Confirmados (estado actual)'}, {code: 'cancelled', label: 'Cancelados (estado actual)'}]
    : [{code: 'parts', label: 'Partes con empleado'}, {code: 'hours_candidate', label: 'Horas candidatas'}];
  return <section className="temporal-panel" aria-label="Análisis por períodos">
    <div className="section-heading temporal-heading"><div><h2><CalendarDays size={19}/> Análisis temporal</h2></div><span className="period-flag">Europe/Madrid</span></div>
    <div className="temporal-filters">
      <label>Período<select name="temporal-preset" value={preset} onChange={e => choosePreset(e.target.value as Preset)}><option value="last30">Últimos 30 días</option><option value="this_month">Este mes</option><option value="previous_month">Mes anterior</option><option value="this_year">Este año</option><option value="custom">Personalizado</option></select></label>
      <label>Desde<input name="temporal-from" type="date" value={start} max={end} onChange={e => {setPreset('custom'); setRange([e.target.value, end]);}}/></label>
      <label>Hasta<input name="temporal-to" type="date" value={end} min={start} onChange={e => {setPreset('custom'); setRange([start, e.target.value]);}}/></label>
      <label>Comparar con<select name="temporal-comparison" value={compare} onChange={e => setCompare(e.target.value as Compare)}><option value="previous">Período anterior</option><option value="year">Año anterior</option><option value="none">Sin comparación</option></select></label>
    </div>
    {(!start || !end || start > end) && <div className="temporal-message">Selecciona un intervalo válido (desde ≤ hasta).</div>}
    {loading && <div className="temporal-message"><RefreshCcw size={15} className="spin"/> Actualizando comparación...</div>}
    {error && <div className="temporal-message error">No se pudo cargar el intervalo: {error}</div>}
    {result && !result.available && <div className="temporal-message">{result.message || 'La información temporal no está disponible para esta tarjeta.'} <button className="button secondary" onClick={onSync}><RefreshCcw size={14}/> Sincronizar</button></div>}
    {result?.available && !loading && totals && result.current && <>
      <div className="temporal-kpis">{primary.map(item => <div className="temporal-kpi" key={item.code}>
        <span>{item.label}</span><strong>{pretty(totals[item.code] || 0)}{kind === 'remote_work' && item.code === 'hours_candidate' ? ' h' : ''}</strong>
        {result.previous && <small title="Variación frente al período comparable">{delta(result.variation_percent?.[item.code])}</small>}
      </div>)}</div>
      {kind === 'ecommerce' && <div className="temporal-values"><strong>Cantidad de líneas confirmadas (UdM)</strong><span>{pretty(result.current.units || 0)}</span></div>}
      {kind === 'ecommerce' && <div className="temporal-values"><strong>Valor de PVs confirmados sin impuestos</strong>{result.current.order_values.length ? result.current.order_values.map(item => <span key={item.currency_id}>{pretty(item.amount_untaxed)} {item.symbol}</span>) : <span>— (no hay pedidos confirmados en el intervalo)</span>}</div>}
      {kind === 'ecommerce' && channel === 'all' && result.current.finance && <div className="temporal-values">
        <strong>Facturación contabilizada · compañía completa (no atribuida a canales/productos)</strong>
        {result.current.finance.by_currency.length ? result.current.finance.by_currency.map(row =>
          <span key={row.currency_id}>{pretty(row.invoiced)} {row.symbol} facturado · {pretty(row.refunded)} {row.symbol} abonos · {row.paid_count} facturas pagadas</span>
        ) : <span>Sin facturas contabilizadas en este intervalo</span>}
      </div>}
      <div className="temporal-chart-head"><b>{kind === 'ecommerce' ? 'Pedidos confirmados' : 'Horas candidatas'} · {formatRange(start, end)}</b><div className="temporal-legend"><span><i className="temporal-key current"/> Actual</span>{result.previous && <span><i className="temporal-key prior"/> Comparable ({formatRange(result.previous.start, result.previous.end)})</span>}</div></div>
      <TrendComparison current={result.current} previous={result.previous || undefined} kind={kind}/>
      {!result.complete && <p className="temporal-alert">Datos incompletos: verifica el límite de extracción antes de utilizar estas cifras.</p>}
    </>}
  </section>;
}
