const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ui = f => fs.readFileSync(path.resolve(__dirname, '..', f), 'utf8');
const page = ui('app/page.tsx');
const projects = ui('components/InstallationsTable.tsx');
const temporal = ui('components/TemporalPanel.tsx');
const alert = ui('components/AlertPanel.tsx');
const profit = ui('components/ProjectProfitability.tsx');

test('favicon.ico multirresolución registrado como ruta Next.js', () => {
  const ico = fs.readFileSync(path.resolve(__dirname, '../app/favicon.ico'));
  assert.equal(ico.readUInt16LE(0), 0);
  assert.equal(ico.readUInt16LE(2), 1);
  assert.ok(ico.readUInt16LE(4) >= 3);
  assert.ok(ico.length > 1000);
});

test('ninguna tarjeta presenta bloque de conflictos ni avisos de desarrollo', () => {
  assert.match(page, /\['archived_projects', 'purchase_conflicts'\]\.includes\(m\.code\)/);
  assert.doesNotMatch(page, /Origen:|Reglas y límites de interpretación|Exporta los agregados|v0\.4\.2|Fase 4/);
  assert.doesNotMatch(projects, /Recuento de proyectos activos|Proyectos e imputaciones|Pendiente validar naturaleza/);
  assert.doesNotMatch(profit, /Importes obtenidos directamente del tablero/);
});

test('CSV junto al filtro por etapas y en el encabezado global del resto de controles', () => {
  assert.match(projects, /className="stage-controls"[\s\S]*id="filter-project-stage"[\s\S]*href=\{`\/api\/v1\/controls\/\$\{encodeURIComponent\(controlId\)\}\/export`\}/);
  assert.match(page, /global-panel-heading[\s\S]*active\.kind !== 'installations'[\s\S]*<a className="button secondary" href=\{`\/api\/v1\/controls\/\$\{active\.id\}\/export/ );
  assert.equal((page.match(/Exportar CSV/g) || []).length, 1);
  assert.equal((projects.match(/Exportar CSV/g) || []).length, 1);
});

test('las notas técnicas temporales no aparecen, pero se advierte sobre datos incompletos', () => {
  assert.doesNotMatch(temporal, /temporal-notes|result\.notes|Valores candidatos/);
  assert.match(temporal, /!result\.complete && <p className="temporal-alert">Datos incompletos/);
});

test('nuevas alertas no incluyen conflictos, sin borrar reglas existentes', () => {
  assert.match(alert, /\.filter\(\(\[code\]\) => !\(kind === 'installations' && code === 'purchase_conflicts'\)\)/);
  assert.match(alert, /config\.rules\.map\(rule/);
  assert.match(alert, /config\.available_metrics\[rule\.metric_code\]/);
});


test('cabecera de proyectos compacta como referencia, accesible y sin contador visible', () => {
  const heading = projects.match(/<div className="section-heading installations-table-header">([\s\S]*?)<\/div>\s*{!hasWriteDate/);
  assert.ok(heading, 'Debe existir la cabecera de Proyectos');
  assert.match(heading[1], /<h2>Proyectos<\/h2><p>Ordenados por última actualización<\/p>/);
  assert.match(heading[1], /<select id="filter-project-stage" aria-label="Filtrar proyectos por etapa"/);
  assert.match(heading[1], /Todas las etapas/);
  assert.match(heading[1], /Exportar CSV/);
  assert.doesNotMatch(heading[1], /Filtrar por etapa|section-counter|proyectos<\/span>/);
});
