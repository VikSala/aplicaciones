const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const component=fs.readFileSync(path.join('components','CalendarIntegrations.tsx'),'utf8');
const workspace=fs.readFileSync(path.join('components','CalendarWorkspace.tsx'),'utf8');
const next=fs.readFileSync('next.config.mjs','utf8');

test('v1.0: los agentes son administrables únicamente por el propietario de la empresa',()=>{
  assert.match(workspace,/canManage&&<button className="button secondary" onClick=\{\(\)=>setShowIntegrations/);
  assert.match(workspace,/showIntegrations&&canManage&&<CalendarIntegrations/);
  assert.match(component,/agent-credentials/);
  assert.match(component,/Revocar esta credencial de IA/);
});

test('v1.0: se presenta el token una sola vez, sin guardarlo en el navegador',()=>{
  assert.match(component,/setSecret\(\{kind:'agent',value:a\.token\}\)/);
  assert.match(component,/setSecret\(null\)/);
  assert.doesNotMatch(component,/localStorage|sessionStorage|document\.cookie/);
  assert.match(component,/readOnly rows=\{3\}/);
});

test('v1.0: exportación autenticada y suscripciones revocables de solo lectura',()=>{
  assert.match(component,/\/export\.ics/);
  assert.match(component,/\/feeds/);
  assert.match(component,/include_details:feedDetails/);
  assert.match(component,/Revocar esta suscripción/);
  assert.match(next,/api\/v1\/calendar-feeds/);
  assert.match(next,/no-referrer/);
});
