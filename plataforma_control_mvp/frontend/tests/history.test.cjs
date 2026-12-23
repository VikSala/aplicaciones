const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const component = fs.readFileSync(path.join(__dirname, '../components/HistoryPanel.tsx'), 'utf8');
const page = fs.readFileSync(path.join(__dirname, '../app/page.tsx'), 'utf8');

test('Bloque B: un panel por tarjeta consulta snapshots del usuario y distingue fechas observadas', () => {
  assert.match(page, /<HistoryPanel key=\{`history:\$\{active\.id\}`\}/);
  assert.match(component, /\/controls\/\$\{encodeURIComponent\(controlId\)\}\/history/);
  assert.match(component, /Valores registrados en cada sincronización, no fechas históricas/);
});

test('Bloque B: al cambiar origen, fecha de sincronización o rango, se invalidan respuestas anteriores', () => {
  assert.match(component, /const key = `\$\{controlId\}:\$\{snapshotTime\}:\$\{days\}:\$\{channel\}`/);
  assert.match(component, /request\?\.key !== key/);
  assert.match(component, /cancelled = true/);
});
