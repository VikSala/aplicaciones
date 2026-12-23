const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const css = fs.readFileSync(path.join(root, 'app/globals.css'), 'utf8');
const files = [
  'app/page.tsx',
  'components/AlertPanel.tsx',
  'components/HistoryPanel.tsx',
  'components/InstallationsTable.tsx',
  'components/NotificationSettings.tsx',
  'components/TemporalPanel.tsx',
];

test('la flecha personalizada se aplica globalmente sin afectar selects multiple', () => {
  assert.match(css, /select:not\(\[multiple\]\):not\(\[size\]\)/);
  assert.match(css, /appearance:\s*none/);
  assert.match(css, /background-position:\s*right 12px center/);
  assert.match(css, /padding-right:\s*38px !important/);
});

test('todos los select e input tienen id o name para evitar el aviso de Chrome', () => {
  for (const f of files) {
    const src = fs.readFileSync(path.join(root, f), 'utf8');
    for (const match of src.matchAll(/<(select|input)\b/g)) {
      const tag = src.slice(match.index, src.indexOf('>', match.index) + 1);
      assert.match(tag, /\b(?:name|id)\s*=/, `${f}: falta name/id cerca de ${src.slice(match.index,match.index+50)}`);
    }
  }
});

test('el filtro comercial sigue vinculado a su id y eventos', () => {
  const page = fs.readFileSync(path.join(root,'app/page.tsx'), 'utf8');
  assert.match(page, /<label htmlFor="ecommerce-channel-filter">Canal comercial<\/label>/);
  assert.match(page, /<select id="ecommerce-channel-filter"/);
  assert.match(page, /setCommerceChannels\(/);
});
