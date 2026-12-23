const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const read = relative => fs.readFileSync(path.resolve(__dirname, '..', relative), 'utf8');
const page = read('app/page.tsx');
const installations = read('components/InstallationsTable.tsx');
const state = read('lib/dashboardState.ts');

test('cada control solo monta una tabla de instalaciones', () => {
  assert.equal((page.match(/<InstallationsTable\b/g) || []).length, 1);
  assert.equal((installations.match(/<table className="installations-table"/g) || []).length, 1);
  assert.equal((installations.match(/className="table-card"/g) || []).length, 1);
});

test('una nueva instantánea reemplaza el componente; el polling sin cambios conserva su identidad', () => {
  assert.match(page, /key=\{`\$\{active\.id\}:\$\{latest\.observed_at \?\? 'sin-fecha'\}`\}/);
  assert.match(page, /key=\{active\.id\} className="control-detail-root"/);
  assert.match(state, /existing\.observed_at === incoming\.observed_at/);
  assert.match(state, /return next;/);
  assert.match(installations, /export const InstallationsTable = memo\(function InstallationsTable/);
});

test('el filtro de etapas se guarda por control y sobrevive a una nueva instantánea', () => {
  assert.match(installations, /window\.sessionStorage\.getItem\(`\$\{STAGE_KEY_PREFIX\}\$\{controlId\}`\)/);
  assert.match(installations, /window\.sessionStorage\.setItem\(`\$\{STAGE_KEY_PREFIX\}\$\{controlId\}`, value\)/);
  assert.match(installations, /onChange=\{e => changeFilter\(e\.target\.value\)\}/);
  assert.match(installations, /changeFilter\(filter === id \? 'all' : id\)/);
});

test('los eventos de redimensionado se limpian cuando se desmonta una tabla', () => {
  assert.match(installations, /useEffect\(\(\) => \(\) => \{[\s\S]*?removeDragListeners\.current\?\.\(\);[\s\S]*?\}, \[\]\)/);
  assert.match(installations, /window\.removeEventListener\('pointermove', move\)/);
  assert.match(installations, /window\.removeEventListener\('pointerup', finish\)/);
  assert.match(installations, /window\.removeEventListener\('pointercancel', cancel\)/);
});

test('un cambio de instantánea no afecta a los otros tipos de controles', () => {
  assert.match(page, /active\.kind === 'installations' && <InstallationsTable/);
  assert.match(page, /active\.kind !== 'installations' && <TemporalPanel/);
  assert.match(page, /<AlertPanel key=\{active\.id\}/);
});
