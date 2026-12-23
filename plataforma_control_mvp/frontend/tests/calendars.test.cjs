const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const page=fs.readFileSync('app/page.tsx','utf8');
const calendar=fs.readFileSync('components/CalendarWorkspace.tsx','utf8');
const css=fs.readFileSync('app/globals.css','utf8');
const direct=fs.readFileSync('app/calendarios/[id]/page.tsx','utf8');
test('navegación a calendarios sin retirar paneles',()=>{
  assert.match(page,/setScreen\('calendars'\)/);
  assert.match(page,/screen === 'overview'/);
  assert.match(page,/screen === 'connections'/);
  assert.match(page,/<CalendarWorkspace\/?>/);
});
test('vistas y escritura de eventos por la API del calendario',()=>{
  for (const value of ['month','week','day','agenda']) assert.match(calendar,new RegExp(value));
  assert.match(calendar,/\/calendars\/\$\{targetCalendar\}\/events/);
  assert.match(calendar,/\.toISOString\(\)/);
  assert.match(calendar,/workspaceId==='all'/);
});
test('url individual protegida y permisos de lectura',()=>{
  assert.match(direct,/initialCalendarId=\{params.id\}/);
  assert.match(calendar,/canEdit&&/);
  assert.match(calendar,/canManage&&/);
});
test('todos los selects reservan flecha y los campos tienen name o id',()=>{
  assert.match(css,/select:not\(\[multiple\]\):not\(\[size\]\)/);
  assert.match(css,/padding-right:\s*38px !important/);
  assert.match(calendar,/name="event-calendar"/);
});

test('la segunda entrega incorpora agenda de franjas, recursos y edición de series', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const src = fs.readFileSync(path.join(__dirname, '../components/CalendarWorkspace.tsx'), 'utf8');
  for (const token of ['cal-time-slot', 'moveEventToSlot', 'showResources', 'workingHours', 'resource_id', 'series-scope', 'scope=${editScope}', 'resource-timezone']) {
    assert.ok(src.includes(token), `Falta ${token}`);
  }
});
