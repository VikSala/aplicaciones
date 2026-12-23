'use client';
import {useEffect, useMemo, useState} from 'react';
import {api, MetricCard, CommerceChannel, pretty} from '@/lib/api';

type Point = {observed_at: string; complete: boolean; cards: MetricCard[]};
type History = {days: number; type: string; points: Point[]};

export function HistoryPanel({controlId, snapshotTime, cards, channel = 'all'}: {
  controlId: string; snapshotTime: string | null; cards: MetricCard[]; channel?: CommerceChannel;
}) {
  const [days, setDays] = useState(30);
  const [metric, setMetric] = useState(cards[0]?.code || '');
  const [request, setRequest] = useState<{key: string; data?: History; error?: string} | null>(null);
  const key = `${controlId}:${snapshotTime}:${days}:${channel}`;
  useEffect(() => {
    let cancelled = false;
    api<History>(`/controls/${encodeURIComponent(controlId)}/history?days=${days}&channel=${channel}`)
      .then(data => {if (!cancelled) setRequest({key, data});})
      .catch(error => {if (!cancelled) setRequest({key, error: (error as Error).message});});
    return () => {cancelled = true;};
  }, [controlId, snapshotTime, days, key]);

  const selected = cards.find(card => card.code === metric) || cards[0];
  const points = useMemo(() => {
    if (request?.key !== key || !request.data || !selected) return [];
    return request.data.points.flatMap(row => {
      const card = row.cards.find(item => item.code === selected.code);
      return card && Number.isFinite(card.value) ? [{at: row.observed_at, value: card.value, complete: row.complete}] : [];
    });
  }, [request, key, selected]);
  const chart = useMemo(() => {
    if (!points.length) return null;
    const min = Math.min(...points.map(p => p.value));
    const max = Math.max(...points.map(p => p.value));
    const range = max - min || 1;
    // Plot by observation time (not by array index), preserving actual gaps.
    const first = Date.parse(points[0].at);
    const last = Date.parse(points[points.length - 1].at);
    const width = last - first || 1;
    const coords = points.map(p => ({x: 8 + (Date.parse(p.at) - first) / width * 624,
      y: 130 - (p.value - min) / range * 106, ...p}));
    return {min, max, coords, path: coords.map((p, i) => `${i ? 'L' : 'M'} ${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(' ')};
  }, [points]);
  const displayDate = (stamp: string) => new Intl.DateTimeFormat('es-ES', {
    timeZone: 'Europe/Madrid', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'
  }).format(new Date(stamp));

  return <div className="chart-card history-panel" data-testid="history-panel">
    <div className="section-heading"><div><h2>Evolución observada de indicadores</h2>
      <p>Valores registrados en cada sincronización, no fechas históricas de eventos de Odoo.</p></div>
      <div className="history-controls">
        <label>Indicador <select name="history-metric" aria-label="Indicador histórico" value={selected?.code || ''}
          onChange={e => setMetric(e.target.value)}>
          {cards.map(card => <option key={card.code} value={card.code}>{card.label} · {card.unit}</option>)}
        </select></label>
        <label>Período <select name="history-period" aria-label="Período de evolución" value={days}
          onChange={e => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map(n => <option key={n} value={n}>{n} días</option>)}
        </select></label>
      </div>
    </div>
    {request?.key !== key ? <p className="catalog-note">Cargando histórico observado…</p>
      : request.error ? <p className="form-error">No se pudo cargar el histórico: {request.error}</p>
      : points.length === 0 ? <p className="empty-small">No hay observaciones disponibles para este indicador.</p>
      : <>
        <div className="history-summary">
          <span>Primera: <strong>{pretty(points[0].value)} {selected?.unit}</strong></span>
          <span>Última: <strong>{pretty(points[points.length - 1].value)} {selected?.unit}</strong></span>
          <span>{points.length} observaciones</span>
        </div>
        {chart && <svg className="history-chart" viewBox="0 0 640 148" role="img"
          aria-label={`Evolución de ${selected?.label} entre ${displayDate(points[0].at)} y ${displayDate(points[points.length-1].at)}`}>
          <line x1="8" y1="130" x2="632" y2="130" stroke="currentColor" opacity=".18"/>
          <line x1="8" y1="24" x2="632" y2="24" stroke="currentColor" opacity=".08"/>
          <path d={chart.path} stroke="#1968aa" fill="none" strokeWidth="2.5" strokeLinejoin="round"/>
          {chart.coords.length === 1 && <circle cx={chart.coords[0].x} cy={chart.coords[0].y} r="3.5" fill="#1968aa"/>}
        </svg>}
        <div className="history-times"><span>{displayDate(points[0].at)}</span><span>{displayDate(points[points.length-1].at)}</span></div>
        {points.some(p => !p.complete) && <p className="catalog-note">Algunas observaciones son incompletas.</p>}
      </>}
  </div>;
}
