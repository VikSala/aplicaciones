"""UTF-8/Excel-friendly CSV exports of aggregates already stored in the dashboard.

Never calls Odoo or exports source credentials, employees or customer records.
"""
import csv
import io
from datetime import datetime, timezone
from fastapi import HTTPException, Response


def safe_cell(v):
    """Neutralize CSV formula injection (including leading whitespace tricks)."""
    if v is None or v is False:
        return ""
    if v is True:
        return "Sí"
    val = str(v)
    if val.lstrip().startswith(("=", "+", "-", "@")) and not _numeric(val):
        return "'" + val
    if val.startswith(("\t", "\r", "\n")):
        return "'" + val
    return val


def _numeric(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def make_csv(payload: dict, observed_at, control_id: str, *, channel="all") -> Response:
    kind = payload.get("kind")
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(["Plataforma de Control", kind, "Datos XML-RPC solo lectura"])
    writer.writerow(["Última sincronización (UTC)", observed_at.isoformat() if observed_at else ""])
    writer.writerow(["Cobertura completa", "Sí" if payload.get("complete") else "No - resultados parciales"])
    writer.writerow([])
    if kind == "installations":
        writer.writerow(["ID proyecto", "Proyecto", "Etapa", "Pedidos compra", "Líneas analíticas",
                         "Horas candidatas", "Compromiso sin impuestos", "Moneda", "Última modificación (UTC)"])
        for item in payload.get("details") or []:
            if item.get("active") is False:
                continue
            currencies = item.get("commitments") or [{}]
            for cur in currencies:
                writer.writerow([safe_cell(x) for x in (
                    item.get("project_id"), item.get("name"), item.get("stage_name"),
                    item.get("purchase_orders"), item.get("analytic_lines"), item.get("candidate_hours"),
                    cur.get("amount_untaxed"), cur.get("currency_symbol"), item.get("write_date"))])
    elif kind == "ecommerce":
        if channel not in ('all', 'manual', 'web'):
            raise HTTPException(422, 'Filtro de canal desconocido')
        if channel != 'all' and not (payload.get('commerce') or {}).get('channel_views', {}).get(channel):
            raise HTTPException(409, 'Sincroniza la tarjeta para exportar el canal seleccionado')
        writer.writerow(['Canal de exportación', {'all': 'Manuales + eCommerce', 'manual': 'Solo manuales', 'web': 'Solo eCommerce'}[channel]])
        if payload.get("period_schema") != 1 or payload.get("daily") is None:
            raise HTTPException(409, "Resincroniza la tarjeta para exportar datos diarios")
        writer.writerow(["Fecha pedido", "Canal", "Moneda", "Pedidos", "Confirmados", "Cancelados",
                         "Borradores", "Valor PV confirmados sin impuestos (NO facturado)", "Cantidad en líneas confirmadas (UdM)"])
        for row in payload["daily"]:
            if channel != 'all' and row.get('channel') != channel:
                continue
            writer.writerow([safe_cell(x) for x in (
                row.get("date"), row.get("channel"), row.get("currency_symbol"), row.get("total"),
                row.get("confirmed"), row.get("cancelled"), row.get("draft"), row.get("amount_untaxed"), row.get('units'))])
    elif kind == "remote_work":
        if payload.get("period_schema") != 1 or payload.get("daily") is None:
            raise HTTPException(409, "Resincroniza la tarjeta para exportar datos diarios")
        writer.writerow(["Fecha del parte", "Partes con empleado", "Horas candidatas (NO coste)"])
        for row in payload["daily"]:
            writer.writerow([safe_cell(x) for x in (row.get("date"), row.get("parts"), row.get("hours_candidate"))])
    else:
        raise HTTPException(400, "Tipo de tarjeta no exportable")
    filename = f"control_{kind}_{datetime.now(timezone.utc):%Y%m%d}_{control_id[:8]}.csv"
    return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
