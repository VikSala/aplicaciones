export type Person = { id: string; username: string; display_name: string };
export type Source = { id: string; alias: string; url: string; database: string; login: string };
export type Control = { id: string; kind: 'ecommerce' | 'installations' | 'remote_work'; title: string; connection_id: string; company_id: number | null; options: Record<string, number>; position: number; image_data?: string | null };
export type OdooOption = {id: number; name: string};
export type OdooCatalog = {companies: OdooOption[]; users: OdooOption[]; employees: OdooOption[];
  projects: OdooOption[]; warnings: string[]; truncated: string[]};
export type MetricCard = { code: string; label: string; value: number; unit: string; provisional?: boolean };
export type EcommerceRanking = {id: number; name: string; units: number; orders: number};
export type FinanceCurrency = {currency_id: number; symbol: string; invoiced: number; refunded: number; paid_count: number; invoice_count: number};
export type CommerceChannel = 'all' | 'manual' | 'web';
export type CommerceChannelView = {cards: MetricCard[]; series: Array<Record<string, string | number>>; top_products: EcommerceRanking[]; top_categories: EcommerceRanking[]};
export type CommerceSummary = {
  channel_views?: Partial<Record<CommerceChannel, CommerceChannelView>>; channel_field?: string | null;
  filter_product_id?: number | null; filter_category_id?: number | null;
  period_from?: string; period_months?: number; max_orders?: number; max_lines?: number;
  orders_analyzed?: number; orders_truncated?: boolean; lines_truncated?: boolean;
  lines_available: boolean; top_products: EcommerceRanking[]; top_categories: EcommerceRanking[];
  finance: {available: boolean; scope?: string; reason?: string | null; by_currency?: FinanceCurrency[]};
};
export type MetricSnapshot = {commerce?: CommerceSummary; kind: string; cards: MetricCard[]; series: Array<Record<string, string | number>>; warnings: string[]; details: Array<Record<string, unknown>>; complete: boolean; data_provenance: string; period_schema?: number | null };
export type MetricsEnvelope = { observed_at: string | null; metrics: MetricSnapshot | null };
export type SyncStatus = { state: string; error_code: string | null; ended_at: string | null };

function cookie(name: string) {
  if (typeof document === 'undefined') return '';
  const encoded = document.cookie.split('; ').find(part => part.startsWith(name + '='));
  return encoded ? decodeURIComponent(encoded.slice(name.length + 1)) : '';
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = options.method || 'GET';
  const headers: Record<string, string> = { 'Accept': 'application/json' };
  if (options.body) headers['Content-Type'] = 'application/json';
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase())) headers['x-csrf-token'] = cookie('control_csrf');
  const res = await fetch(`/api/v1${path}`, { ...options, headers: { ...headers, ...options.headers }, credentials: 'same-origin', cache: 'no-store' });
  if (!res.ok) {
    let message = `Error ${res.status}`;
    try { const body = await res.json(); message = typeof body.detail === 'string' ? body.detail : message; } catch {}
    throw new Error(message);
  }
  return res.json();
}

export const pretty = (value: number) => new Intl.NumberFormat('es-ES', { maximumFractionDigits: 2 }).format(value);
export const dateFmt = (value: string | null) => value ? new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Madrid' }).format(new Date(value)) : 'Sin sincronizar';
export const kindLabel = (kind: Control['kind']) => ({ ecommerce: 'E-Commerce', installations: 'Instalaciones', remote_work: 'Trabajo remoto' }[kind]);
