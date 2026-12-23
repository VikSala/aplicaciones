"""Project profitability directly from Odoo 18's read-only dashboard data.

Never rebuild costs by adding purchase orders or invoices: Odoo has complex
rules for billed/unbilled amounts and avoids double-counting by design.
"""
from math import isfinite

from app.odoo import OdooError, relation_id


def amount(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise OdooError("El tablero de Odoo contiene un importe no válido")
    return round(float(value), 2)


def read_amounts(item, category):
    if not isinstance(item, dict):
        raise OdooError("El desglose de rentabilidad de Odoo no es válido")
    pending_key, posted_key = (("to_invoice", "invoiced") if category == "revenues"
                               else ("to_bill", "billed"))
    if pending_key not in item or posted_key not in item:
        raise OdooError("El tablero de Odoo no incluye las columnas necesarias")
    pending, posted = amount(item[pending_key]), amount(item[posted_key])
    return {"expected": round(pending + posted, 2), "pending": pending, "posted": posted}


def parse_section(items, labels, category):
    section = items.get(category)
    if not isinstance(section, dict) or not isinstance(section.get("data"), list):
        raise OdooError("El tablero de Odoo no incluye el desglose necesario")
    if not isinstance(section.get("total"), dict):
        raise OdooError("El tablero de Odoo no incluye totales verificables")
    rows = []
    for item in section["data"]:
        if not isinstance(item, dict):
            raise OdooError("Fila de rentabilidad de Odoo inválida")
        section_id = item.get("id")
        if not isinstance(section_id, str):
            raise OdooError("Identificador de rentabilidad de Odoo inválido")
        label = labels.get(section_id) or section_id.replace("_", " ").capitalize()
        if not isinstance(label, str):
            label = section_id.replace("_", " ").capitalize()
        rows.append({"label": label[:180], **read_amounts(item, category)})
    # The source totals are *Odoo's totals*. Never silently substitute a sum of
    # individual rows (Odoo can reconcile or adjust internally).
    return {"rows": rows, "total": read_amounts(section["total"], category)}


def normalize_panel(panel, currency_symbols):
    """Whitelist financial values; strip potentially sensitive panel buttons/actions."""
    if not isinstance(panel, dict):
        raise OdooError("Odoo no devolvió los datos del tablero")
    raw_items = panel.get("profitability_items")
    if not isinstance(raw_items, dict) or not isinstance(raw_items.get("revenues"), dict) or not isinstance(raw_items.get("costs"), dict):
        return {"available": False, "reason": "Este proyecto no tiene rentabilidad disponible en el tablero Odoo."}
    labels = panel.get("profitability_labels")
    if not isinstance(labels, dict):
        labels = {}
    revenues = parse_section(raw_items, labels, "revenues")
    costs = parse_section(raw_items, labels, "costs")
    net = {key: round(revenues["total"][key] + costs["total"][key], 2)
           for key in ("expected", "pending", "posted")}
    cid = relation_id(panel.get("currency_id"))
    symbol = currency_symbols.get(cid) or "Divisa no disponible"
    return {"available": True, "source": "odoo_project_get_panel_data", "currency_symbol": symbol,
            "revenues": revenues, "costs": costs, "net": net}
