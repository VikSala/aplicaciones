const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const childProcess = require('node:child_process');
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'control-projects-'));
let utils;
try {
  const source = path.resolve(__dirname, '../lib/projects.ts');
  childProcess.execFileSync('tsc', ['--target', 'es2020', '--module', 'commonjs', '--lib', 'es2020,dom', '--skipLibCheck', '--outDir', work, source], {stdio:'pipe'});
  utils = require(path.join(work, 'projects.js'));
} finally {
  fs.rmSync(work, {recursive:true, force:true});
}

test('traduce solo las etapas conocidas por ID y nombre, también para instantáneas antiguas', () => {
  assert.equal(utils.stageName({stage_id:1,stage_name:'To Do'}), 'Pendientes');
  assert.equal(utils.stageName({stage_id:2,stage_name:'In Progress'}), 'En ejecución');
  assert.equal(utils.stageName({stage_id:3,stage_name:'Done'}), 'Finalizado y cobrado');
  assert.equal(utils.stageName({stage_id:6,stage_name:'Finalizado y pasado a cobro'}), 'Finalizado y pasado a cobro');
  assert.equal(utils.stageName({stage_id:10,stage_name:'Done'}), 'Done');
  assert.equal(utils.stageName({stage_id:3,stage_name:'Cancelado'}), 'Cancelado');
});

test('ordena por ultima modificación real y no por fecha de creación o pedidos', () => {
  const rows = [
    {project_id:1,write_date:'2026-10-19 20:00:00'},
    {project_id:2,write_date:'2026-10-20 11:00:00'},
    {project_id:3,write_date:'2026-10-20 11:00:00'},
    {project_id:4,write_date:''},
  ];
  assert.deepEqual(rows.sort(utils.compareLastProjectUpdate).map(x=>x.project_id),[3,2,1,4]);
});

test('enlace al tablero real de optimaluz usa el ID solicitado y la conexión correcta', () => {
  assert.deepEqual(utils.projectOdooLink('https://optimaluz.com/', 240), {
    url:'https://optimaluz.com/odoo/action-540/240/project-dashboard',dashboard:true,
  });
  assert.equal(utils.projectOdooLink('https://optimaluz.com', 666).url,
    'https://optimaluz.com/odoo/action-540/666/project-dashboard');
  assert.equal(utils.projectOdooLink('https://www.optimaluz.com', 241).dashboard,true);
});

test('otros orígenes van a la ficha del proyecto, nunca se reutiliza action-540', () => {
  assert.deepEqual(utils.projectOdooLink('https://otro-odoo.es/',7),{
    url:'https://otro-odoo.es/web#id=7&model=project.project&view_type=form',dashboard:false,
  });
  assert.equal(utils.projectOdooLink('https://eviloptimaluz.com', 7).dashboard,false);
  assert.equal(utils.projectOdooLink('javascript:alert(1)', 240),null);
  assert.equal(utils.projectOdooLink('https://u:p@optimaluz.com', 240),null);
  assert.equal(utils.projectOdooLink('https://optimaluz.com', 0),null);
});

test('las fichas están restringidas a proyectos activos y la columna de advertencias desaparece',()=>{
  const table=fs.readFileSync(path.resolve(__dirname,'../components/InstallationsTable.tsx'),'utf8');
  assert.match(table,/row\.active !== false/);
  assert.match(table,/setOpenProjectId\(row\.project_id\)/);
  assert.doesNotMatch(table,/<th>Advertencias<\/th>/);
  assert.match(table,/Ver tablero en Odoo/);
});
