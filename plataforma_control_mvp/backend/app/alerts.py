"""Explainable, opt-in alerts on per-owner numeric aggregate KPIs.

Alerts do not modify source Odoo, infer margins or evaluate incomplete extracts.
A rule remains in place if a subsequent snapshot is incomplete.
"""
from math import isfinite
from sqlalchemy.orm import Session
from app import models

ALERT_METRICS = {
    "ecommerce": {
        "web_orders": "Pedidos web (todos)",
        "web_confirmed": "Web confirmados",
        "web_cancelled": "Web cancelados",
        "manual_orders": "Pedidos manuales",
        "manual_confirmed": "Manuales confirmados",
    },
    "installations": {
        "active_projects": "Instalaciones activas",
        "purchase_orders_linked": "Pedidos de compra vinculados",
        "analytic_lines_linked": "Líneas analíticas vinculadas",
        "purchase_conflicts": "Referencias con conflicto de imputación (diagnóstico)",
    },
    "remote_work": {
        "assigned_tasks": "Tareas asignadas / visibles",
        "done_tasks": "Tareas en estado hecho",
        "in_progress_tasks": "Tareas en curso",
        "timesheet_lines": "Partes con empleado",
    },
}
OPERATORS = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}


def rule_matches(value: float, operator: str, threshold: float) -> bool:
    if operator == "gt":
        return value > threshold
    if operator == "gte":
        return value >= threshold
    if operator == "lt":
        return value < threshold
    if operator == "lte":
        return value <= threshold
    raise ValueError("Comparador de alerta no admitido")


def rule_json(rule):
    return {"id": rule.id, "control_id": rule.control_id, "metric_code": rule.metric_code,
            "label": rule.metric_code,
            "operator": rule.operator, "threshold": rule.threshold, "severity": rule.severity,
            "created_at": rule.created_at.isoformat() if rule.created_at else None}


def event_json(event):
    return {"id": event.id, "rule_id": event.rule_id, "observed_value": event.observed_value,
            "opened_at": event.opened_at.isoformat(),
            "resolved_at": event.resolved_at.isoformat() if event.resolved_at else None,
            "acknowledged_at": event.acknowledged_at.isoformat() if event.acknowledged_at else None}


def evaluate_rules(db: Session, control: models.Control, payload: dict, rules=None):
    """Run inside caller's transaction. Does not commit.

    Skip ALL rules on incomplete data (a potentially truncated count must never
    open or resolve an alert). Missing/provisional/non-finite metrics are skipped.
    """
    if payload.get("kind") != control.kind or payload.get("complete") is not True:
        return 0
    valid_codes = ALERT_METRICS.get(control.kind, {})
    values = {m.get("code"): m for m in payload.get("cards", []) if isinstance(m, dict)}
    if rules is None:
        rules = db.query(models.AlertRule).filter_by(owner_id=control.owner_id, control_id=control.id).all()
    transitions = 0
    for rule in rules:
        if rule.metric_code not in valid_codes:
            continue
        card = values.get(rule.metric_code)
        if not card or (card.get("provisional") and rule.metric_code != "purchase_conflicts"):
            continue
        v = card.get("value")
        if type(v) not in (int, float) or not isfinite(float(v)):
            continue
        current = db.query(models.AlertEvent).filter_by(owner_id=control.owner_id,
            control_id=control.id, rule_id=rule.id, resolved_at=None).order_by(models.AlertEvent.opened_at.desc()).first()
        active = rule_matches(float(v), rule.operator, rule.threshold)
        if active and current is None:
            event = models.AlertEvent(owner_id=control.owner_id, control_id=control.id,
                                      rule_id=rule.id, observed_value=float(v))
            db.add(event)
            # Import inside the function to keep alert rules independent of mail setup.
            from app.notifications import enqueue_new_alert
            enqueue_new_alert(db, control, rule, event)
            transitions += 1
        elif not active and current is not None:
            current.resolved_at = models.now()
            transitions += 1
        elif active and current is not None:
            current.observed_value = float(v)
    return transitions
