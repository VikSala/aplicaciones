/** Pure display/link helpers; no Odoo requests, safe to use with cached snapshots. */
const KNOWN_STAGES: Record<number, [string, string]> = {
  1: ['To Do', 'Pendientes'],
  2: ['In Progress', 'En ejecución'],
  3: ['Done', 'Finalizado y cobrado'],
};

export function stageName(row: {stage_id?: number | null; stage_name?: string}) {
  const raw = row.stage_name || 'Sin etapa';
  const mapping = row.stage_id ? KNOWN_STAGES[row.stage_id] : undefined;
  return mapping && mapping[0] === raw ? mapping[1] : raw;
}

export function compareLastProjectUpdate(a: {project_id: number; write_date?: string | null}, b: {project_id: number; write_date?: string | null}) {
  const dates = (b.write_date || '').localeCompare(a.write_date || '');
  return dates || b.project_id - a.project_id;
}

/** The dashboard action 540 is confirmed only on optimaluz.com from the user's Odoo URL.
 * In other instances, linking directly to action 540 would risk opening the wrong page.
 * Fall back to the conventional Odoo project form instead.
 */
export function projectOdooLink(sourceUrl: string | undefined, id: number) {
  if (!sourceUrl || !Number.isSafeInteger(id) || id < 1) return null;
  try {
    const base = new URL(sourceUrl);
    if (!['https:', 'http:'].includes(base.protocol) || base.username || base.password) return null;
    const host = base.hostname.toLowerCase();
    if (host === 'optimaluz.com' || host === 'www.optimaluz.com') {
      return {url: `${base.origin}/odoo/action-540/${id}/project-dashboard`, dashboard: true};
    }
    return {url: `${base.origin}/web#id=${id}&model=project.project&view_type=form`, dashboard: false};
  } catch {return null;}
}
