const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const page = fs.readFileSync(path.join(__dirname, '../app/page.tsx'), 'utf8');
const panel = fs.readFileSync(path.join(__dirname, '../components/CommercePanel.tsx'), 'utf8');
const temporal = fs.readFileSync(path.join(__dirname, '../components/TemporalPanel.tsx'), 'utf8');

test('Bloque C: selectores de Odoo buscan productos y categorias en la conexión privada', () => {
  assert.match(page, /ecommerce-options\?\$\{args\}/);
  assert.match(page, /setProductId\(e\.target\.value\)/);
  assert.match(page, /setCategoryId\(e\.target\.value\)/);
  assert.match(page, /options\.product_id = Number\(productId\)/);
  assert.match(page, /options\.category_id = Number\(categoryId\)/);
  assert.match(page, /configChanged[\s\S]*optionsChanged/);
});
test('Bloque C: importe facturado independiente de producto, canal y pedidos', () => {
  assert.match(panel, /toda la compañía Odoo/);
  assert.match(panel, /Facturas con estado «Pagado»/);
  assert.match(panel, /Cobros reales:/);
  assert.doesNotMatch(panel, /Importe cobrado/);
  assert.match(temporal, /channel === 'all' && result\.current\.finance/);
  assert.match(page, /<CommercePanel data=\{latest\.metrics\.commerce\}/);
});

test('Bloque C: filtro global compartido entre métricas, rankings, gráfico y comparativa', () => {
  assert.match(page, /id="ecommerce-channel-filter"/);
  assert.match(page, /commerceView\?\.cards/);
  assert.match(page, /<CommercePanel data=\{latest\.metrics\.commerce\} channel=\{commerceChannel\}/);
  assert.match(page, /<Trend series=\{visibleSeries\}/);
  assert.match(page, /<TemporalPanel[\s\S]*channel=\{commerceChannel\}/);
  assert.match(temporal, /channel\s*=\s*'all'/);
  assert.doesNotMatch(temporal, /setChannel\(/);
  assert.match(panel, /channel !== 'all'/);
});

test('Bloque C: histórico y CSV también respetan el canal seleccionado', () => {
  assert.match(page, /<HistoryPanel[\s\S]*channel=\{commerceChannel\}/);
  assert.match(page, /\?channel=\$\{commerceChannel\}/);
});
