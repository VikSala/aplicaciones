'use client';
import {useMemo} from 'react';

export function Trend({series, kind}: {series: Array<Record<string, string | number>>; kind: string}) {
  const data = useMemo(() => series.slice(-12).map(d => ({
    period: String(d.period),
    web: Number(d.web || 0), manual: Number(d.manual || 0), hours: Number(d.hours_candidate || 0)
  })), [series]);
  if (!data.length) return <div className="empty-small">Todavía no hay una serie temporal disponible para esta tarjeta.</div>;
  const max = Math.max(1, ...data.map(d => kind === 'ecommerce' ? Math.max(d.web, d.manual) : d.hours));
  return <div className="trend" role="img" aria-label="Evolución mensual de los datos sincronizados">
    {data.map(item => <div className="trend-col" key={item.period}>
      <div className="trend-bars">
        {kind === 'ecommerce' ? <>
          <div className="trend-bar web" title={`${item.period}: ${item.web} pedidos web`} style={{height: `${item.web ? Math.max(2, item.web / max * 100) : 0}%`}} />
          <div className="trend-bar manual" title={`${item.period}: ${item.manual} pedidos manuales`} style={{height: `${item.manual ? Math.max(2, item.manual / max * 100) : 0}%`}} />
        </> : <div className="trend-bar manual" title={`${item.period}: ${item.hours} horas candidatas`} style={{height: `${Math.max(2, item.hours / max * 100)}%`}} />}
      </div>
      <span>{item.period.slice(5)}</span>
    </div>)}
  </div>;
}
