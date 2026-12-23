'use client';
import {memo, useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type KeyboardEvent as ReactKeyboardEvent} from 'react';
import {CalendarDays, Clock3, Download, ExternalLink, FileText, ListTodo, ShoppingCart, ChartNoAxesCombined, X} from 'lucide-react';
import {createPortal} from 'react-dom';
import {pretty} from '@/lib/api';
import {stageName, projectOdooLink, compareLastProjectUpdate} from '@/lib/projects';
import {ProjectProfitability} from '@/components/ProjectProfitability';

type Commitment = {currency_symbol?: string; amount_untaxed: number};
type ProjectRow = {
  project_id: number;
  name?: string;
  active?: boolean;
  stage_id?: number | null;
  stage_name?: string;
  write_date?: string | null;
  create_date?: string | null;
  date_start?: string | null;
  date_deadline?: string | null;
  task_count?: number | null;
  closed_tasks?: number | null;
  purchase_orders?: number;
  analytic_lines?: number;
  candidate_hours?: number;
  commitments?: Commitment[];
};

const WIDTH_KEY = 'plataforma_control_project_column_width_v012';
const STAGE_KEY_PREFIX = 'plataforma_control_project_stage_';
const DEFAULT_WIDTH = 320;
const MIN_WIDTH = 190;
const MAX_WIDTH = 790;

function stageKey(row: ProjectRow) {return row.stage_id ? String(row.stage_id) : 'none';}
function parseOdooDatetime(value?: string | null) {
  if (!value) return '';
  // Odoo XML-RPC delivers naive UTC datetime strings. Interpret them as UTC.
  return value.includes('T') ? value : value.replace(' ', 'T') + 'Z';
}
function dateTimeLabel(value?: string | null) {
  if (!value) return 'No disponible';
  const dt = new Date(parseOdooDatetime(value));
  return Number.isNaN(dt.getTime()) ? 'No disponible' : new Intl.DateTimeFormat('es-ES', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Madrid',
  }).format(dt);
}
function dateLabel(value?: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'No definida';
  const [y, m, d] = value.split('-');
  return `${d}/${m}/${y}`;
}

function ProjectDetail({project, controlId, odooUrl, onClose}: {project: ProjectRow; controlId: string; odooUrl?: string; onClose: () => void}) {
  const label = String(project.name || `Proyecto #${project.project_id}`);
  const link = projectOdooLink(odooUrl, project.project_id);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeButton.current?.focus();
    const esc = (event: KeyboardEvent) => {if (event.key === 'Escape') onClose();};
    document.addEventListener('keydown', esc);
    return () => document.removeEventListener('keydown', esc);
  }, [onClose]);
  return createPortal(<div className="project-detail-backdrop" onMouseDown={e => {if (e.target === e.currentTarget) onClose();}}>
    <section className="project-detail-panel" role="dialog" aria-modal="true" aria-labelledby="project-detail-title">
      <div className="project-detail-header">
        <div><span className="eyebrow navy">INSTALACIONES · PROYECTO #{project.project_id}</span>
          <h2 id="project-detail-title">{label}</h2>
          <span className="pill stage-pill">{stageName(project)}</span>
        </div>
        <button ref={closeButton} className="project-detail-close" onClick={onClose} aria-label="Cerrar detalle del proyecto"><X size={21}/></button>
      </div>
      <div className="project-detail-body">
        <div className="project-detail-section-title"><ListTodo size={18}/> Resumen operativo</div>
        <div className="project-detail-stats">
          <div><ListTodo size={18}/><span>Tareas</span><strong>{project.task_count == null ? '—' : pretty(project.task_count)}</strong><small>{project.closed_tasks == null ? 'Sin datos de tareas' : `${pretty(project.closed_tasks)} cerradas`}</small></div>
          <div><FileText size={18}/><span>Partes de horas</span><strong>{pretty(project.analytic_lines || 0)}</strong><small>Líneas analíticas vinculadas</small></div>
          <div><Clock3 size={18}/><span>Horas candidatas</span><strong>{pretty(project.candidate_hours || 0)} h</strong></div>
          <div><ShoppingCart size={18}/><span>Pedidos de compra</span><strong>{pretty(project.purchase_orders || 0)}</strong><small>Pedidos vinculados</small></div>
        </div>
        <div className="project-detail-section-title"><CalendarDays size={18}/> Fechas del proyecto</div>
        <div className="project-detail-dates">
          <div><span>Última modificación en Odoo</span><b>{dateTimeLabel(project.write_date)}</b></div>
          <div><span>Creado</span><b>{dateTimeLabel(project.create_date)}</b></div>
          <div><span>Inicio previsto</span><b>{dateLabel(project.date_start)}</b></div>
          <div><span>Fecha límite</span><b>{dateLabel(project.date_deadline)}</b></div>
        </div>
        <div className="project-detail-section-title"><ChartNoAxesCombined size={18}/> Rentabilidad</div>
        <ProjectProfitability controlId={controlId} projectId={project.project_id}/>
      </div>
      <div className="project-detail-footer">
        <button className="button secondary" onClick={onClose}>Cerrar</button>
        {link ? <a className="button primary" href={link.url} target="_blank" rel="noopener noreferrer"><ExternalLink size={16}/>{link.dashboard ? 'Ver tablero en Odoo' : 'Ver proyecto en Odoo'}</a>
          : <span className="project-detail-note">No está disponible la URL de la conexión Odoo.</span>}
      </div>
    </section>
  </div>, document.body);
}

export const InstallationsTable = memo(function InstallationsTable({details, odooUrl, controlId}: {details: Array<Record<string, unknown>>; odooUrl?: string; controlId: string}) {
  const [filter, setFilter] = useState('all');
  const [projectWidth, setProjectWidth] = useState(DEFAULT_WIDTH);
  const [openProjectId, setOpenProjectId] = useState<number | null>(null);
  const drag = useRef<{startX: number; startWidth: number} | null>(null);
  const removeDragListeners = useRef<(() => void) | null>(null);
  const closeProject = useCallback(() => setOpenProjectId(null), []);

  useEffect(() => {
    // Snapshot-key remounts discard stale table DOM. Restore only this card's
    // stage selection so a periodic or manual sync does not clear the filter.
    try {
      setFilter(window.sessionStorage.getItem(`${STAGE_KEY_PREFIX}${controlId}`) || 'all');
    } catch { /* Storage may be unavailable (private browsing). */ }
  }, [controlId]);

  const changeFilter = useCallback((value: string) => {
    setFilter(value);
    try { window.sessionStorage.setItem(`${STAGE_KEY_PREFIX}${controlId}`, value); }
    catch { /* The filter still works without storage. */ }
  }, [controlId]);

  useEffect(() => {
    try {
      const raw = Number(window.localStorage.getItem(WIDTH_KEY));
      if (raw && Number.isFinite(raw)) setProjectWidth(Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, raw)));
    } catch { /* Browser storage can be disabled. */ }
  }, []);

  const rows = useMemo(() => (details as ProjectRow[]).filter(row => row.active !== false).sort(compareLastProjectUpdate), [details]);
  const hasWriteDate = rows.length === 0 || rows.every(row => !!row.write_date);
  const options = useMemo(() => {
    const stages = new Map<string, string>();
    rows.forEach(row => stages.set(stageKey(row), stageName(row)));
    // Keep the existing OPT selector order (3,6,2,1); change names, not workflow order.
    const originalOrder = [3, 6, 2, 1];
    return [...stages.entries()].sort((a, b) => {
      const ia = originalOrder.indexOf(Number(a[0]));
      const ib = originalOrder.indexOf(Number(b[0]));
      if (ia >= 0 && ib >= 0) return ia - ib;
      if (ia >= 0) return -1;
      if (ib >= 0) return 1;
      return a[1].localeCompare(b[1], 'es');
    });
  }, [rows]);
  const visible = useMemo(() => rows.filter(row => filter === 'all' || stageKey(row) === filter), [rows, filter]);
  const project = rows.find(row => row.project_id === openProjectId);
  // The component is keyed per card, but also handle updated project lists.
  useEffect(() => {
    if (openProjectId !== null && !rows.some(row => row.project_id === openProjectId)) {
      setOpenProjectId(null);
    }
  }, [rows, openProjectId]);

  useEffect(() => {
    if (filter !== 'all' && !options.some(([id]) => id === filter)) changeFilter('all');
  }, [filter, options, changeFilter]);

  useEffect(() => () => {
    // A fresh snapshot unmounts this table. Do not leak global drag listeners.
    removeDragListeners.current?.();
  }, []);

  function keyboardResize(e: ReactKeyboardEvent<HTMLSpanElement>) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const next = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, projectWidth + (e.key === 'ArrowLeft' ? -20 : 20)));
    setProjectWidth(next);
    try {window.localStorage.setItem(WIDTH_KEY, String(next));} catch {}
  }

  function startResize(e: ReactPointerEvent<HTMLSpanElement>) {
    if (e.button !== 0) return;
    e.preventDefault();
    removeDragListeners.current?.();
    drag.current = {startX: e.clientX, startWidth: projectWidth};
    const move = (event: PointerEvent) => {
      if (!drag.current) return;
      setProjectWidth(Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, drag.current.startWidth + event.clientX - drag.current.startX)));
    };
    const cleanup = () => {
      drag.current = null;
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', finish);
      window.removeEventListener('pointercancel', cancel);
      removeDragListeners.current = null;
    };
    const finish = (event: PointerEvent) => {
      if (drag.current) {
        const width = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, drag.current.startWidth + event.clientX - drag.current.startX));
        try {window.localStorage.setItem(WIDTH_KEY, String(width));} catch {}
      }
      cleanup();
    };
    const cancel = () => cleanup();
    removeDragListeners.current = cleanup;
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', finish);
    window.addEventListener('pointercancel', cancel);
  }

  return <div className="table-card">
    <div className="stage-overview"><div className="stage-overview-head"><b>Distribución actual por etapas</b></div><div className="stage-overview-grid">{options.map(([id, name]) => {
      const count = rows.filter(r => stageKey(r) === id).length;
      return <button key={id} className={`stage-overview-item ${filter === id ? 'selected' : ''}`} onClick={() => changeFilter(filter === id ? 'all' : id)} title={`Filtrar por ${name}`}><span title={name}>{name}</span><strong>{count}</strong></button>;
    })}</div></div>
    <div className="section-heading installations-table-header">
      <div><h2>Proyectos</h2><p>Ordenados por última actualización</p></div>
      <div className="stage-controls">
        <select id="filter-project-stage" aria-label="Filtrar proyectos por etapa" value={filter} onChange={e => changeFilter(e.target.value)}>
          <option value="all">Todas las etapas</option>
          {options.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
        <a className="button secondary" href={`/api/v1/controls/${encodeURIComponent(controlId)}/export`} download><Download size={16}/> Exportar CSV</a>
      </div>
    </div>
    {!hasWriteDate && <p className="table-note">Sincroniza esta tarjeta para obtener la fecha de modificación y el orden correcto de todos los proyectos.</p>}
    <div className="table-scroll">
      <table className="installations-table" style={{width: projectWidth + 785}}>
        <colgroup>
          <col style={{width: projectWidth}}/><col style={{width: 225}}/>
          <col style={{width: 100}}/><col style={{width: 130}}/><col style={{width: 125}}/>
          <col style={{width: 205}}/>
        </colgroup>
        <thead><tr>
          <th className="project-header">Proyecto<span role="separator" aria-orientation="vertical" aria-label="Cambiar ancho de la columna Proyecto" title="Arrastra para ajustar el ancho" className="column-resizer" tabIndex={0} aria-valuemin={MIN_WIDTH} aria-valuemax={MAX_WIDTH} aria-valuenow={projectWidth} onKeyDown={keyboardResize} onPointerDown={startResize}/></th>
          <th>Etapa</th><th>Pedidos</th><th>Líneas analíticas</th><th>Horas candidatas</th><th>Compras comprometidas</th>
        </tr></thead>
        <tbody>{visible.map(row => {
          const commitments = row.commitments || [];
          const label = String(row.name || `Proyecto #${row.project_id}`);
          const odooLink = projectOdooLink(odooUrl, row.project_id);
          return <tr key={row.project_id}>
            <td><div className="project-name-actions"><button type="button" className="project-name project-name-button" title={`Ver detalle: ${label}`} onClick={() => setOpenProjectId(row.project_id)}>{label}</button>{odooLink && <a href={odooLink.url} target="_blank" rel="noopener noreferrer" className="project-external-link" aria-label={`Abrir ${label} en Odoo`} title="Abrir directamente en Odoo"><ExternalLink size={15}/></a>}</div><div className="project-id">#{row.project_id}{row.write_date ? ` · ${dateTimeLabel(row.write_date)}` : ''}</div></td>
            <td><span className="pill stage-pill" title={stageName(row)}>{stageName(row)}</span></td>
            <td>{pretty(Number(row.purchase_orders || 0))}</td>
            <td>{pretty(Number(row.analytic_lines || 0))}</td>
            <td>{pretty(Number(row.candidate_hours || 0))} h</td>
            <td>{commitments.length ? commitments.map((v, i) => <div key={i}>{pretty(v.amount_untaxed)} <small>{v.currency_symbol || 'Actualiza datos'}</small></div>) : '—'}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
    {visible.length === 0 && <p className="table-note">No hay proyectos activos en esta etapa.</p>}
    <p className="table-note">Pulsa en el nombre para ver la ficha o en el icono de enlace para abrir Odoo directamente. Puedes arrastrar el borde derecho de «Proyecto» para cambiar su anchura.</p>
    {project && <ProjectDetail key={project.project_id} project={project} controlId={controlId} odooUrl={odooUrl} onClose={closeProject}/>}
  </div>;
});
