'use client';
import {useEffect, useState} from 'react';
import {AlertTriangle, RefreshCw} from 'lucide-react';
import {api} from '@/lib/api';

type Amounts = {expected: number; pending: number; posted: number};
type ProfitabilitySection = {rows: Array<Amounts & {label: string}>; total: Amounts};
type Profitability =
  | {available: false; reason: string}
  | {available: true; currency_symbol: string; source: string;
     revenues: ProfitabilitySection; costs: ProfitabilitySection; net: Amounts};

const number = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 0, maximumFractionDigits: 2});
function money(value: number, symbol: string) {
  return `${number.format(value)} ${symbol}`;
}
function percent(net: number, base: number) {
  return Math.abs(base) > 0.000001 ? `${Math.round(100 * net / base) >= 0 ? '+' : ''}${Math.round(100 * net / base)}%` : null;
}

export function ProjectProfitability({controlId, projectId}: {controlId: string; projectId: number}) {
  const [data, setData] = useState<Profitability | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError(null);
    setLoading(true);
    api<Profitability>(`/controls/${encodeURIComponent(controlId)}/projects/${projectId}/profitability`,
      {signal: controller.signal})
      .then(value => {if (!controller.signal.aborted) setData(value);})
      .catch(err => {if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Error al consultar Odoo');})
      .finally(() => {if (!controller.signal.aborted) setLoading(false);});
    return () => controller.abort();
  }, [controlId, projectId, retry]);

  if (loading) return <div className="project-profitability-status" role="status"><RefreshCw size={16} className="spinning"/> Consultando la rentabilidad del tablero de Odoo…</div>;
  if (error) return <div className="project-profitability-status project-profitability-error" role="alert">
    <AlertTriangle size={17}/><span>No se pudo cargar la rentabilidad: {error}. Puedes consultarla desde «Ver tablero en Odoo».</span>
    <button type="button" className="button secondary" onClick={() => setRetry(v => v + 1)}>Reintentar</button>
  </div>;
  if (!data || !data.available) return <div className="project-profitability-status">{data?.reason || 'Este proyecto no dispone de rentabilidad accesible en Odoo.'}</div>;

  const {revenues, costs, net, currency_symbol: symbol} = data;
  const showRows = (section: ProfitabilitySection) => section.rows.map((row, index) => <tr key={`${row.label}-${index}`}>
    <td>{row.label}</td><td>{money(row.expected, symbol)}</td><td>{money(row.pending, symbol)}</td><td>{money(row.posted, symbol)}</td>
  </tr>);
  const showTotal = (label: string, amounts: Amounts, className = '') => <tr className={`project-profitability-total ${className}`}>
    <th scope="row">{label}</th><td>{money(amounts.expected, symbol)}</td><td>{money(amounts.pending, symbol)}</td><td>{money(amounts.posted, symbol)}</td>
  </tr>;
  const showNet = (amounts: Amounts) => <tr className="project-profitability-net">
    <th scope="row">Total</th>
    {(['expected', 'pending', 'posted'] as const).map(k => <td key={k} className={amounts[k] >= 0 ? 'project-positive' : 'project-negative'}>
      <strong>{money(amounts[k], symbol)}</strong>
      {percent(amounts[k], revenues.total[k]) !== null && <small>{percent(amounts[k], revenues.total[k])}</small>}
    </td>)}
  </tr>;

  return <div className="project-profitability">
    <div className="project-profitability-scroll"><table aria-label="Rentabilidad del proyecto calculada por Odoo">
      <thead><tr><th>Ingresos</th><th>Previsto</th><th>A facturar</th><th>Facturado</th></tr></thead>
      <tbody>{showRows(revenues)}{showTotal('Ingresos totales', revenues.total)}</tbody>
      <tbody><tr className="project-profitability-subhead"><th>Costes</th><th>Previsto</th><th>A facturar</th><th>Facturado</th></tr>
        {showRows(costs)}{showTotal('Coste total', costs.total)}
        {showNet(net)}
      </tbody>
    </table></div>
  </div>;
}
