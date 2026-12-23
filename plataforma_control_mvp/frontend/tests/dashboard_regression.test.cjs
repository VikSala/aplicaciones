const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const cp = require('node:child_process');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'dashboard-state-'));
let state;
try {
  const src = path.resolve(__dirname, '../lib/dashboardState.ts');
  cp.execFileSync('tsc', ['--target','es2020','--module','commonjs','--lib','es2020,dom','--skipLibCheck','--noEmitOnError','false','--outDir',temp,src], {stdio:'pipe'});
  state = require(path.join(temp,'dashboardState.js'));
} finally {
  fs.rmSync(temp,{recursive:true,force:true});
}
const snap = (time, label='') => ({observed_at:time,metrics:{kind:'installations',cards:[{label}],details:[]}});
const stat = (state, ended_at=null) => ({state, error_code:null, ended_at});
const item = (id, time, status='done') => ({id,m:snap(time),s:stat(status,time)});

test('el polling no cambia la identidad de los datos cuando el snapshot es idéntico', () => {
  const old = {instalaciones: snap('2026-10-20T07:00:00Z')};
  assert.equal(state.mergeMetrics(old,[item('instalaciones','2026-10-20T07:00:00Z')]),old);
});

test('un polling atrasado no sustituye datos recientes de la tarjeta', () => {
  const old = {instalaciones:snap('2026-10-20T07:10:00Z')};
  assert.equal(state.mergeMetrics(old,[item('instalaciones','2026-10-20T07:00:00Z')]),old);
  const fresh = state.mergeMetrics(old,[item('instalaciones','2026-10-20T07:20:00Z')]);
  assert.equal(fresh.instalaciones.observed_at,'2026-10-20T07:20:00Z');
  assert.notEqual(fresh,old);
});

test('una actualización de una tarjeta no sustituye el resultado de otra', () => {
  const ecom = snap('2026-10-20T06:00:00Z');
  const old = {instalaciones:snap('2026-10-20T07:00:00Z'), ecom};
  const fresh = state.mergeMetrics(old,[item('instalaciones','2026-10-20T07:30:00Z')]);
  assert.equal(fresh.ecom,ecom);
  assert.equal(Object.keys(fresh).length,2);
});

test('el estado de sincronización sin novedades no provoca render adicional', () => {
  const old = {instalaciones:stat('done','2026-10-20T07:00:00Z')};
  const result = state.mergeStatuses(old,[item('instalaciones','2026-10-20T07:00:00Z')]);
  assert.equal(result,old);
});

test('la interfaz desmonta el panel al cambiar de tarjeta y separa la ficha con un portal', () => {
  const page = fs.readFileSync(path.resolve(__dirname,'../app/page.tsx'),'utf8');
  const projects = fs.readFileSync(path.resolve(__dirname,'../components/InstallationsTable.tsx'),'utf8');
  assert.match(page,/key=\{active\.id\} className="control-detail-root"/);
  assert.match(page,/data-control-kind=\{active\.kind\}/);
  assert.match(page,/generation !== pollGeneration\.current/);
  assert.match(page,/setInterval\(\(\) => void refreshData\(controls\), 12000\)/);
  assert.match(projects,/createPortal\(<div className="project-detail-backdrop"/);
  assert.match(projects,/<a href=\{odooLink\.url\} target="_blank" rel="noopener noreferrer"/);
  assert.match(projects,/setOpenProjectId\(row\.project_id\)/);
});
