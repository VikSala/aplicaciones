const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const table = fs.readFileSync(path.resolve(__dirname, '../components/InstallationsTable.tsx'), 'utf8');
const component = fs.readFileSync(path.resolve(__dirname, '../components/ProjectProfitability.tsx'), 'utf8');
const page = fs.readFileSync(path.resolve(__dirname, '../app/page.tsx'), 'utf8');

test('la ficha sustituye compras comprometidas por la rentabilidad oficial de Odoo', () => {
  assert.match(table, /<ProjectProfitability controlId=\{controlId\} projectId=\{project\.project_id\}\s*\/>/);
  assert.doesNotMatch(table, /<div className="project-detail-finance">/);
  assert.match(table, /Rentabilidad/);
  assert.match(table, /<ProjectDetail key=\{project\.project_id\}/);
});

test('la consulta de rentabilidad permanece restringida al control y al proyecto actual', () => {
  assert.match(page, /<InstallationsTable[\s\S]*key=\{`\$\{active\.id\}:\$\{latest\.observed_at \?\? \'sin-fecha\'\}`\}[\s\S]*controlId=\{active\.id\}/);
  assert.match(component, /\[controlId, projectId, retry\]/);
  assert.match(component, /controller\.abort\(\)/);
  assert.match(component, /\/controls\/\$\{encodeURIComponent\(controlId\)\}\/projects\/\$\{projectId\}\/profitability/);
});

test('la tabla muestra importes de Odoo, sin reconstruir los costes desde compras', () => {
  for (const label of ['Ingresos', 'Costes', 'Previsto', 'A facturar', 'Facturado', 'Total']) {
    assert.ok(component.includes(label), `Falta encabezado ${label}`);
  }
  assert.match(component, /revenues\.total/);
  assert.match(component, /costs\.total/);
  assert.match(component, /net/);
  assert.doesNotMatch(component, /purchase_orders|commitments|analytic_lines/);
  assert.match(component, /role="status"/);
  assert.match(component, /role="alert"/);
});
