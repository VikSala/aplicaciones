"""v1.0.0: scoped telephone-agent API, revocation, secure ICS exports."""
from datetime import datetime, timedelta, timezone

from test_calendars import client, register, login, create_calendar


def when(days=3, hour=9, minutes=0):
    d = datetime.now(timezone.utc)+timedelta(days=days)
    return d.replace(hour=hour, minute=minutes, second=0, microsecond=0)


def payload(start=None, **extras):
    a = start or when()
    return {'title':'Visita instalación', 'start_at':a.isoformat(),
            'end_at':(a+timedelta(minutes=60)).isoformat(),
            'request_key':'telefono-primera-0001', **extras}


def create_agent(client, h, wid, cid, write=True):
    r=client.post(f'/api/v1/workspaces/{wid}/agent-credentials',headers=h,json={
        'name':'Asistente telefónico','calendar_id':cid,'can_write':write})
    assert r.status_code == 201, r.text
    return r.json()


def bearer(token):
    return {'authorization':f'Bearer {token}'}


def test_agent_scopes_lifecycle_idempotency_and_audit(client):
    owner=register(client,'owner')
    wid,cid=create_calendar(client,owner)
    another=client.post(f'/api/v1/workspaces/{wid}/calendars',headers=owner,json={'name':'Otros'}).json()['id']
    human=client.post(f'/api/v1/calendars/{cid}/events',headers=owner,json={
        'title':'Evento manual','start_at':when(days=4).isoformat(),
        'end_at':(when(days=4)+timedelta(hours=1)).isoformat()})
    assert human.status_code==201,human.text
    agent=create_agent(client,owner,wid,cid)
    assert 'token' in agent
    assert 'token' not in client.get(f'/api/v1/workspaces/{wid}/agent-credentials').text
    h=bearer(agent['token'])
    assert client.get('/api/v1/agent/context',headers=h).json()['calendar']['id']==cid
    assert client.get('/api/v1/agent/context').status_code==401
    assert client.get('/api/v1/agent/context',headers=bearer('wrong')).status_code==401
    first=client.post('/api/v1/agent/appointments',headers=h,json=payload())
    assert first.status_code==201,first.text
    eid=first.json()['id']
    again=client.post('/api/v1/agent/appointments',headers=h,json=payload())
    assert again.status_code==201,again.text
    assert again.json()['id']==eid
    modified=payload(title='Otra visita')
    assert client.post('/api/v1/agent/appointments',headers=h,json=modified).status_code==409
    assert client.get(f'/api/v1/agent/appointments/{eid}',headers=h).json()['id']==eid
    start=when(days=2).isoformat();end=when(days=5).isoformat()
    listed=client.get('/api/v1/agent/appointments',headers=h,params={'start':start,'end':end})
    assert listed.status_code==200 and len(listed.json())==1
    assert client.patch(f'/api/v1/agent/appointments/{human.json()["id"]}',headers=h,json={'title':'Hack'}).status_code==404
    assert client.patch(f'/api/v1/agent/appointments/{eid}',headers=h,json={'title':'Modificada'}).status_code==200
    assert client.patch(f'/api/v1/calendars/{another}/events/{eid}',headers=owner,json={'title':'No'}).status_code==404
    assert client.post(f'/api/v1/agent/appointments/{eid}/cancel',headers=h).status_code==200
    assert client.post(f'/api/v1/agent/appointments/{eid}/cancel',headers=h).status_code==200
    logs=client.get(f'/api/v1/calendars/{cid}/audit').json()
    assert {'agent_create','agent_update','agent_cancel'}.issubset({a['action'] for a in logs})
    revoked=client.delete(f'/api/v1/workspaces/{wid}/agent-credentials/{agent["id"]}',headers=owner)
    assert revoked.status_code==200
    assert client.get('/api/v1/agent/context',headers=h).status_code==401


def test_agent_permissions_isolation_and_slots(client):
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    other=client.post('/api/v1/workspaces',headers=h,json={'name':'Segunda'}).json()['id']
    other_cid=client.get(f'/api/v1/workspaces/{other}/calendars').json()[0]['id']
    assert client.post(f'/api/v1/workspaces/{wid}/agent-credentials',headers=h,json={
        'name':'Scope inválido','calendar_id':other_cid}).status_code==422
    read=create_agent(client,h,wid,cid,False)
    r=bearer(read['token'])
    assert client.get('/api/v1/agent/context',headers=r).status_code==200
    assert client.post('/api/v1/agent/appointments',headers=r,json=payload()).status_code==403
    owner2=register(client,'other')
    assert client.get(f'/api/v1/workspaces/{wid}/agent-credentials').status_code==404
    assert client.delete(f'/api/v1/workspaces/{wid}/agent-credentials/{read["id"]}',headers=owner2).status_code==404
    owner=login(client,'owner')
    write=create_agent(client,owner,wid,cid,True)
    wh=bearer(write['token'])
    slot=client.get('/api/v1/agent/slots',headers=wh,params={
        'start':when().isoformat(),'end':when(hour=13).isoformat(), 'duration_minutes':60})
    assert slot.status_code==200,slot.text
    assert len(slot.json()['slots'])>0
    appt=client.post('/api/v1/agent/appointments',headers=wh,json=payload())
    assert appt.status_code==201,appt.text
    avail=client.get('/api/v1/agent/availability',headers=wh,params={
        'start':when().isoformat(),'end':when(hour=10).isoformat()})
    assert avail.status_code==200 and avail.json()['available'] is False
    assert client.get('/api/v1/agent/slots',headers=wh,params={
        'start':when().isoformat(),'end':when(hour=11).isoformat()}).json()['slots'] == [
        {'start_at':when(hour=10).isoformat(), 'end_at':when(hour=11).isoformat()}]
    assert client.get('/api/v1/agent/availability',headers=wh,params={
        'start':when(days=-1).isoformat(),'end':when().isoformat()}).status_code==422
    # Browser login cannot stand in for the dedicated agent bearer.
    assert client.get('/api/v1/agent/context').status_code==401


def test_agent_rate_limit(client):
    h=register(client,'limit')
    wid,cid=create_calendar(client,h)
    token=create_agent(client,h,wid,cid,False)['token']
    hdr=bearer(token)
    assert all(client.get('/api/v1/agent/context',headers=hdr).status_code==200 for _ in range(60))
    too_many=client.get('/api/v1/agent/context',headers=hdr)
    assert too_many.status_code==429
    assert too_many.headers['retry-after']=='60'


def test_calendar_ics_subscriptions_redacted_or_full_and_revoked(client):
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    begins=when(days=2)
    r=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json={
        'title':'Consulta privada, señor Fernández','description':'Contiene datos sensibles\nSegunda línea',
        'start_at':begins.isoformat(), 'end_at':(begins+timedelta(hours=1)).isoformat()})
    assert r.status_code==201,r.text
    params={'start':when(days=1).isoformat(),'end':when(days=4).isoformat()}
    direct=client.get(f'/api/v1/calendars/{cid}/export.ics',params=params)
    assert direct.status_code==200,direct.text
    assert direct.headers['cache-control']=='no-store'
    assert 'BEGIN:VCALENDAR' in direct.text
    assert 'Consulta privada' in direct.text
    assert 'DESCRIPTION:Contiene datos sensibles\\nSegunda línea' in direct.text
    assert '\r\n' in direct.text
    assert client.get(f'/api/v1/calendars/{cid}/export.ics').status_code==422
    feed=client.post(f'/api/v1/calendars/{cid}/feeds',headers=h,json={'name':'Apple iCal'})
    assert feed.status_code==201,feed.text
    url=feed.json()['url']
    assert 'pcf_' in url
    masked=client.get(url)
    assert masked.status_code==200,masked.text
    assert 'SUMMARY:Ocupado' in masked.text
    assert 'Consulta privada' not in masked.text
    assert masked.headers['referrer-policy']=='no-referrer'
    assert url not in client.get(f'/api/v1/calendars/{cid}/feeds').text
    full=client.post(f'/api/v1/calendars/{cid}/feeds',headers=h,json={
        'name':'Google con detalles','include_details':True})
    assert full.status_code==201
    assert 'Consulta privada' in client.get(full.json()['url']).text
    assert client.delete(f'/api/v1/calendars/{cid}/feeds/{feed.json()["id"]}',headers=h).status_code==200
    assert client.get(url).status_code==404
    assert client.get(full.json()['url']).status_code==200
    assert client.get('/api/v1/calendar-feeds/pcf_fake.ics').status_code==404


def test_ics_no_access_to_other_company(client):
    one=register(client,'one')
    wid,cid=create_calendar(client,one)
    other=register(client,'two')
    assert client.get(f'/api/v1/calendars/{cid}/export.ics',params={
        'start':when(days=2).isoformat(),'end':when(days=4).isoformat()}).status_code==404
    assert client.post(f'/api/v1/calendars/{cid}/feeds',headers=other,json={'name':'Bad'}).status_code==404
    assert client.get(f'/api/v1/calendars/{cid}/feeds').status_code==404


def test_expiration_and_human_calendar_outside_agent_authority(client):
    from app.db import SessionLocal
    from app import models
    h=register(client,'expiry')
    wid,cid=create_calendar(client,h)
    agent=create_agent(client,h,wid,cid,True)
    headers=bearer(agent['token'])
    human=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json={
        'title':'Reunión confidencial','start_at':when().isoformat(),
        'end_at':when(hour=10).isoformat()})
    assert human.status_code==201
    # Agent sees only busy periods; it cannot read human title from its list.
    occupied=client.get('/api/v1/agent/availability',headers=headers,params={
        'start':when().isoformat(),'end':when(hour=10).isoformat()})
    assert occupied.status_code==200
    assert 'Reunión confidencial' not in occupied.text
    listed=client.get('/api/v1/agent/appointments',headers=headers,params={
        'start':when(days=2).isoformat(),'end':when(days=4).isoformat()})
    assert listed.json()==[]
    assert client.get(f'/api/v1/agent/appointments/{human.json()["id"]}',headers=headers).status_code==404
    with SessionLocal() as db:
        token=db.get(models.CalendarAgentCredential,agent['id'])
        token.expires_at=models.now()-timedelta(seconds=1)
        db.commit()
    assert client.get('/api/v1/agent/context',headers=headers).status_code==401


def test_resource_conflict_with_human_event_in_second_calendar(client):
    from zoneinfo import ZoneInfo
    h=register(client,'resourceowner')
    wid,cid=create_calendar(client,h)
    second=client.post(f'/api/v1/workspaces/{wid}/calendars',headers=h,json={'name':'Segundo'}).json()['id']
    r=client.post(f'/api/v1/workspaces/{wid}/resources',headers=h,json={
        'name':'Técnico 1','timezone':'Europe/Madrid',
        'weekly_hours':{'0':['09:00','18:00']}})
    assert r.status_code==201,r.text
    rid=r.json()['id']
    now=datetime.now(ZoneInfo('Europe/Madrid'))
    days=(0-now.weekday())%7
    if days<2:days+=7
    local=(now+timedelta(days=days)).replace(hour=10,minute=0,second=0,microsecond=0)
    human=client.post(f'/api/v1/calendars/{second}/events',headers=h,json={
        'title':'Visita manual','start_at':local.isoformat(),
        'end_at':(local+timedelta(hours=1)).isoformat(),'resource_id':rid})
    assert human.status_code==201,human.text
    agent=create_agent(client,h,wid,cid,True)
    headers=bearer(agent['token'])
    assert client.post('/api/v1/agent/appointments',headers=headers,
        json=payload(start=local,resource_id=rid)).status_code==409
    free=client.post('/api/v1/agent/appointments',headers=headers,json=payload(
        start=local+timedelta(hours=1),resource_id=rid,request_key='telefono-otra-0002'))
    assert free.status_code==201,free.text
    assert free.json()['resource_id']==rid


def test_unicode_ics_line_folding_and_newline_escape():
    from app.calendar_integrations import ics_document
    from app import models
    title='Reunión del equipo ñáéíóú ' * 20
    now=datetime.now(timezone.utc)
    e=models.CalendarEvent(id='5a6fa99c-5ce7-439f-9f0e-2f26c469a25c',calendar_id='demo',
        title=title,description='Línea uno\r\nBEGIN:VEVENT\nLínea dos',
        location='Planta 1, despacho',kind='meeting',status='confirmed',
        start_at=now,end_at=now+timedelta(hours=1),blocks_availability=True)
    result=ics_document([e],'Reuniones',True)
    assert all(len(physical)<=75 for physical in result.split(b'\r\n'))
    assert b'DESCRIPTION:L\xc3\xadnea uno\\nBEGIN:VEVENT\\nL\xc3\xadnea dos' in result
    assert result.count(b'BEGIN:VEVENT')==2  # One VEVENT; the second occurrence is escaped inside DESCRIPTION.
    assert result.startswith(b'BEGIN:VCALENDAR\r\n') and result.endswith(b'END:VCALENDAR\r\n')
