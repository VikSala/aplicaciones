// Run through `node --test frontend/tests/temporal_identity.test.cjs` from project root.
// Uses the installed TypeScript CLI to compile the pure TypeScript helper without Next.js dependencies.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const childProcess = require('node:child_process');
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'control-temporal-'));
let utils;
try {
  const source = path.resolve(__dirname, '../lib/temporalIdentity.ts');
  childProcess.execFileSync('tsc', ['--target', 'es2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', work, source], {stdio: 'pipe'});
  utils = require(path.join(work, 'temporalIdentity.js'));
} finally {
  fs.rmSync(work, {recursive: true, force: true});
}
const {temporalRequestKey: key, currentTemporalState: current} = utils;
const main = () => key('odoo1', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-01', '2026-10-19', 'previous', 'all');

test('las respuestas antiguas no se muestran al cambiar de tarjeta', () => {
  const old = {key: main(), result: {total: 12}};
  assert.equal(current(main(), old), old);
  assert.equal(current(key('odoo2', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-01', '2026-10-19', 'previous', 'all'), old), null);
});
test('los filtros, intervalos y sincronización invalidan resultados anteriores', () => {
  const old = {key: main(), result: {total: 12}};
  const changed = [
    key('odoo1', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-02', '2026-10-19', 'previous', 'all'),
    key('odoo1', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-01', '2026-10-20', 'previous', 'all'),
    key('odoo1', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-01', '2026-10-19', 'year', 'all'),
    key('odoo1', 'ecommerce', '2026-10-19T08:00:00Z', '2026-10-01', '2026-10-19', 'previous', 'web'),
    key('odoo1', 'ecommerce', '2026-10-20T08:00:00Z', '2026-10-01', '2026-10-19', 'previous', 'all'),
  ];
  for (const id of changed) assert.equal(current(id, old), null);
});
test('canal no crea falsas diferencias para trabajo remoto', () => {
  const a = key('work', 'remote_work', 'snapshot', '2026-10-01', '2026-10-19', 'none', 'all');
  const b = key('work', 'remote_work', 'snapshot', '2026-10-01', '2026-10-19', 'none', 'web');
  assert.equal(a, b);
});
test('el resultado vacío nunca se atribuye a otra consulta', () => {
  assert.equal(current(main(), null), null);
  assert.equal(current(main(), {key:'old', result:null, error:'Error anterior'}), null);
});

test('orden de paneles: global antes del temporal y alertas después', () => {
  const jsx = fs.readFileSync(path.resolve(__dirname, '../app/page.tsx'), 'utf8');
  const global = jsx.indexOf('<div className="metric-grid">');
  const chart = jsx.indexOf('<Trend series={visibleSeries}');
  const installations = jsx.indexOf('<InstallationsTable');
  const temporal = jsx.indexOf('<TemporalPanel key=');
  const alerts = jsx.indexOf('<AlertPanel key=');
  assert.ok(global >= 0 && chart >= 0 && installations >= 0 && temporal >= 0 && alerts >= 0);
  assert.ok(global < chart && chart < temporal && installations < temporal && temporal < alerts);
  assert.equal(jsx.match(/<TemporalPanel key=/g)?.length, 1);
});
