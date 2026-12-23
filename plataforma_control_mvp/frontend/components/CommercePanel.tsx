import {CommerceSummary, CommerceChannel, pretty} from '@/lib/api';

export function CommercePanel({data, channel}: {data?: CommerceSummary; channel: CommerceChannel}) {
  if (!data) return <section className="commerce-panel"><p>Sincroniza la tarjeta para obtener el análisis comercial avanzado.</p></section>;
  const filtered = !!(data.filter_product_id || data.filter_category_id);
  const channelView = data.channel_views?.[channel];
  const rankings = channelView || data;
  return <section className="commerce-panel" aria-label="Análisis comercial y facturación">
    <div className="section-heading"><div><h2>Productos y categorías</h2><p>Clasificación por cantidad solicitada en líneas de pedidos confirmados del canal seleccionado (estado actual).</p></div></div>
    {!data.lines_available ? <p className="temporal-alert">Rankings no disponibles por cobertura parcial, límite de líneas o permisos de Odoo.</p> :
      <div className="commerce-rankings">
        {([['Productos más vendidos', rankings.top_products], ['Categorías más vendidas', rankings.top_categories]] as const).map(([name, rows]) => <div className="commerce-ranking" key={name}>
          <h3>{name}</h3>{!rows.length ? <p>Sin líneas confirmadas en esta selección.</p> :
          <ol>{rows.map(row => <li key={row.id}><span title={row.name}>{row.name}</span><strong>{pretty(row.units)} <small>UdM · {row.orders} ped.</small></strong></li>)}</ol>}
        </div>)}
      </div>}
    {channel !== 'all' && <p className="commerce-note">La facturación no se puede atribuir con fiabilidad al canal manual o eCommerce. Selecciona «Manuales + eCommerce» para consultar las cifras contables de toda la compañía.</p>}
    {channel === 'all' && <><div className="section-heading commerce-finance-heading"><div><h2>Facturación y estado de pago</h2><p>Facturas de cliente contabilizadas desde {data.period_from || "el inicio del período"} en toda la compañía Odoo; independientes del canal comercial.</p></div></div>
    {(filtered || channel !== 'all') && <p className="commerce-note">Los filtros de canal, producto y categoría solo se aplican a los pedidos. Las facturas corresponden a la compañía completa, sin atribución por producto ni canal.</p>}
    {data.finance?.available ? <>
      {!data.finance.by_currency?.length ? <p>Sin facturas contabilizadas de cliente en la compañía consultada.</p> :
        <div className="commerce-finance-grid">{data.finance.by_currency.map(row => <div className="commerce-finance-card" key={row.currency_id}>
          <h3>{row.symbol}</h3><div><span>Facturado (antes de abonos)</span><b>{pretty(row.invoiced)} {row.symbol}</b></div>
          <div><span>Abonos contabilizados</span><b>{pretty(row.refunded)} {row.symbol}</b></div>
          <div><span>Facturas con estado «Pagado»</span><b>{row.paid_count} / {row.invoice_count}</b></div>
          <small>Estado contable: no equivale al dinero ingresado en el banco.</small>
        </div>)}</div>}
    </> : <p className="temporal-alert">Facturación no disponible: {data.finance?.reason || 'revisa permisos y límite de extracción'}.</p>}
    <p className="commerce-note"><strong>Cobros reales:</strong> no se calcula ningún importe de cobros sin verificar conciliaciones y su naturaleza. «Pagado» es un estado de Odoo, no una prueba bancaria.</p></>}
  </section>;
}
