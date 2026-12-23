from datetime import datetime, timezone
from app import models
from app.db import SessionLocal
from tests.test_api import client, register, header


def test_period_endpoint_auth_owner_legacy_and_validation(client):
    csrf = register(client, 'persona_a')
    connection = client.post('/api/v1/odoo-connections', headers=header(csrf), json={
        'alias': 'OSE', 'url': 'https://odoo.example.com', 'database': 'db',
        'login': 'integration', 'password': 'private'
    })
    assert connection.status_code == 201, connection.text
    control = client.post('/api/v1/controls', headers=header(csrf), json={
        'title': 'Pedidos', 'kind': 'ecommerce', 'connection_id': connection.json()['id']
    })
    assert control.status_code == 201, control.text
    cid = control.json()['id']
    start = f'/api/v1/controls/{cid}/period?start=2026-10-01&end=2026-10-31'
    assert client.get(start).json()['reason'] == 'sin_sincronizacion'
    with SessionLocal() as db:
        user = db.query(models.User).filter_by(email='persona_a').one()
        db.add(models.Snapshot(owner_id=user.id, control_id=cid, payload={
            'kind': 'ecommerce', 'complete': True, 'period_schema': 1, 'daily': [
                {'date': '2026-10-10', 'channel': 'web', 'currency_id': 125, 'currency_symbol': '€',
                 'total': 1, 'confirmed': 1, 'cancelled': 0, 'draft': 0, 'amount_untaxed': 15},
            ]
        }))
        db.commit()
    result = client.get(start + '&channel=web').json()
    assert result['available'] is True
    assert result['current']['totals']['confirmed'] == 1
    assert result['variation_percent']['confirmed'] is None
    assert client.get(f'/api/v1/controls/{cid}/period?start=2026-12-01&end=2026-01-01').status_code == 422
    register(client, 'persona_b')
    assert client.get(start).status_code == 404
