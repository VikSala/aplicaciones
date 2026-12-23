const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const page = fs.readFileSync(require('path').resolve(__dirname, '../app/page.tsx'), 'utf8');
const lib = fs.readFileSync(require('path').resolve(__dirname, '../lib/api.ts'), 'utf8');

test('Bloque A: reutiliza el formulario para edición y creación y carga opciones del Odoo actual', () => {
  assert.match(page, /function openControlEditor\(control\?: Control\)/);
  assert.match(page, /async function saveControl\(e: FormEvent\)/);
  assert.match(page, /\/odoo-connections\/\$\{encodeURIComponent\(connectionId\)\}\/catalog/);
  for (const field of ['companies', 'users', 'employees', 'projects']) {
    assert.match(page, new RegExp('catalog\\?\\.' + field));
    assert.match(lib, new RegExp('\\b' + field + ': OdooOption\\[\\]'));
  }
});

test('Bloque A: operaciones independientes sin botones anidados', () => {
  assert.match(page, /className="control-tile"/);
  assert.match(page, /className="tile-actions"/);
  assert.match(page, /\/controls\/\$\{id\}\/duplicate/);
  assert.match(page, /\/controls\/order/);
});

test('Bloque A: limpiar métricas de la sesión al editar el origen o filtros', () => {
  assert.match(page, /configChanged[\s\S]*delete next\[saved\.id\]/);
  assert.match(page, /Si cambias tipo, origen o filtros, se reinician las métricas/);
  assert.match(page, /window\.confirm\('Cambiar el origen, el tipo o los filtros/);
});
