import base64
import time

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .configuration import CRON, MANAGER
from .. import commercial, workbook
from ..backend import Backend
from ..rpc import Issue, reason

ATTACHMENT_ID = 433695


class Job(models.Model):
    _name = 'ocu.job'
    _description = 'Proceso privado de actualización comercial'

    config_id = fields.Many2one('ocu.config', required=True, index=True, ondelete='cascade')
    dataset = fields.Json()
    work = fields.Json(default=list)
    position = fields.Integer(default=0)
    offset = fields.Integer(default=0)
    image = fields.Binary(attachment=False)
    report = fields.Binary(attachment=False)
    notes = fields.Text()
    _sql_constraints = [('one_job', 'unique(config_id)', 'Ya hay un proceso en curso.')]

    def _active_config(self):
        cfg = self.config_id
        user = cfg.requester_id
        if not user.active or cfg.company_id not in user.company_ids:
            raise Issue('El solicitante ya no tiene acceso a la compañía.')
        cfg = cfg.with_user(user).with_context({}, allowed_company_ids=[cfg.company_id.id], bin_size=False)
        if not cfg.env.user.has_group(MANAGER):
            raise Issue('El solicitante ya no es responsable de Inventario.')
        cfg.check_access('write')
        return cfg

    def _db(self, cfg, cid):
        if not cid:
            return Backend(env=cfg.env, company=cfg.company_id.id)
        conn = self.env['ocu.connection'].browse(cid).exists()
        if not conn or not conn.active or conn.config_id != self.config_id or not conn.enabled or not conn.url:
            raise Issue('La conexión de la ejecución ha cambiado.')
        return conn._backend()

    def _source(self, cfg):
        files = workbook.parse(cfg._documents())
        connections = self.config_id.connection_ids.filtered(lambda r: r.enabled and r.url)
        legacy = connections.filtered(lambda r: r.role == 'legacy')
        targets = connections.filtered(lambda r: r.role == 'target')
        def key(conn):
            return (conn.url, conn.db, conn.remote_company)
        if len(set(map(key, targets))) != len(targets):
            raise Issue('Hay destinos repetidos. Revise las conexiones.')
        if legacy and any(key(c)[:2] == key(legacy)[:2] for c in targets):
            raise Issue('Odoo 16 debe ser una fuente independiente de solo lectura.')
        base = self.env['ir.config_parameter'].get_param('web.base.url', '').rstrip('/').lower()
        if any(c.url == base and c.db == self.env.cr.dbname for c in connections):
            raise Issue('La base actual ya está incluida. Quite la conexión que apunta a este Odoo.')
        try:
            quantities = self._db(cfg, 0).stock('OSE')
        except Exception as exc:
            raise Issue('OSE · ' + reason(exc)) from None
        extra = {}
        if legacy:
            try:
                extra = self._db(cfg, legacy.id).stock('Odoo 16', quantities)
            except Exception as exc:
                raise Issue('Odoo 16 · ' + reason(exc)) from None
        total = commercial.quantities(quantities, extra)
        result = workbook.classify(files, total)
        xlsx = workbook.report(files, result)
        summary = [f"Stock proveedor · {len(files['stock'])} referencias. OSE · {len(total)}. "
                   + (f'Odoo 16 · {len(extra)} referencias activas con stock positivo.' if legacy else 'Odoo 16 omitido.'),
                   ' · '.join(f"{key} {len(result['columns'][key])}" for key in ('VS', 'VN', 'VD', 'VZ'))]
        if result['conflicts']:
            summary.append(f"Sin cambio de prefijo por conflicto ({len(result['conflicts'])}) · "
                           + ', '.join(result['conflicts'][:15]))
        work = [dict(cid=0, label='OSE (Odoo actual)', verify_stock=True)]
        work += [dict(cid=conn.id, label=conn.name) for conn in targets]
        result.pop('columns')
        result.pop('conflicts')
        result['upcoming'] = sorted(result['upcoming'])
        self.write(dict(dataset=result, report=base64.b64encode(xlsx), work=work, notes='\n'.join(summary)))
        cfg._status(state='preparing', summary=self.notes + '\nComprobando los destinos.')

    def _load_image(self, cfg):
        attachment = cfg.env['ir.attachment'].browse(ATTACHMENT_ID).exists()
        if (not attachment or attachment.type != 'binary'
                or not (attachment.mimetype or '').startswith('image/') or not attachment.datas):
            raise Issue(f'No se encuentra una imagen accesible en /web/content/{ATTACHMENT_ID}. '
                        'Se necesita para los nuevos VZ.')
        return attachment.datas

    def _prepare(self, cfg):
        work = list(self.work)
        current = dict(work[self.position])
        refresh = self.dataset.get('refresh', False)
        try:
            db = self._db(cfg, current['cid'])
            data = dict(self.dataset)
            data['upcoming'] = set(data['upcoming'])
            data['mirror'] = bool(current['cid'])
            if refresh and db.company != current['company']:
                raise Issue('Ha cambiado la compañía del usuario técnico.')
            plan, skipped = commercial.prepare(db, data)
            if any(row['icon'] for row in plan) and not self.image:
                self.image = self._load_image(cfg)
        except AccessError:
            raise Issue(current['label'] + ' · Acceso denegado a productos o a la imagen 433695.') from None
        except Exception as exc:
            raise Issue(current['label'] + ' · ' + reason(exc)) from None
        current.update(plan=plan, company=db.company)
        work[self.position] = current
        label = current['label'] + (' (revisado)' if refresh else '')
        changes = sum(len(a['ids']) for a in plan if not a.get('notice'))
        notes = self.notes + f"\n{label} · {changes} registros con cambios antes de revisar los avisos."
        if skipped:
            notes += f" Plantillas omitidas por variantes incompatibles ({len(skipped)}) · " + ', '.join(skipped[:15])
        complete = self.position + 1 == len(work)
        first = 1 if refresh else 0
        self.write(dict(work=work, notes=notes, position=first if complete else self.position + 1))
        if complete and (refresh or len(work) == 1):
            self.dataset = False
        cfg._status(state='running' if complete or refresh else 'preparing', summary=notes)

    def _verify_stock(self, cfg):
        # This runs in a new cron transaction after the last local batch commits.
        saved = commercial.saved_stock(self._db(cfg, 0))
        calculated = self.dataset['local']
        confirmed = {s: saved[s] for s in calculated if s in saved}
        if not confirmed:
            raise Issue('No se pudo confirmar ninguna referencia del lote en OSE.')
        differences = sum(confirmed.get(s) != qty for s, qty in calculated.items())
        notes = self.notes + f'\nStock Alicante leído de OSE · {len(confirmed)} referencias.'
        if differences:
            notes += f' Se revisan los destinos por {differences} diferencias con el cálculo inicial.'
            self.dataset = dict(self.dataset, local=confirmed, refresh=True)
        else:
            # The validated plans already contain the exact values read back.
            self.dataset = False
        self.notes = notes
        cfg._status(summary=notes)

    def _apply(self, cfg):
        if self.position and self.dataset:
            if self.dataset.get('refresh'):
                self._prepare(cfg)
            else:
                self._verify_stock(cfg)
            return False
        current = self.work[self.position]
        plan = current['plan']
        label = current['label']
        start = time.monotonic()
        index = self.offset
        notices = current.get('notices', 0)
        step = None
        try:
            if index < len(plan):
                db = self._db(cfg, current['cid'])
                if db.company != current['company']:
                    raise Issue('Ha cambiado la compañía del usuario técnico.')
                image = self.image.decode('ascii') if self.image else None
                while index < len(plan) and index - self.offset < 100:
                    step = plan[index]
                    count = commercial.apply(db, step, image)
                    if step.get('notice'):
                        notices += count
                    index += 1
                    if time.monotonic() - start > 12:
                        break
        except Exception as exc:
            fields_changed = ('out_of_stock_message' if step and step.get('notice')
                              else ', '.join(step['values']) if step else '')
            where = f" · {step['model']} ID {step['ids'][:5]} · {fields_changed}" if step else ''
            raise Issue(label + where + ' · ' + reason(exc)) from None
        if index < len(plan):
            if notices != current.get('notices', 0):
                work = list(self.work)
                work[self.position] = dict(current, notices=notices)
                self.work = work
            self.offset = index
            cfg._status(summary=self.notes + f'\n{label} · Lote {index} de {len(plan)}.')
            return False
        notes = self.notes + f'\n{label} · Finalizado. Avisos de falta de stock actualizados · {notices}.'
        self.write(dict(position=self.position + 1, offset=0, notes=notes))
        if self.position == len(self.work):
            cfg._status(state='done', summary=self.notes, result=self.report, result_name='Excel_Base.xlsx')
            return True
        cfg._status(summary=self.notes)
        return False

    @api.model
    def _cron(self):
        service = self.sudo().with_context({}, bin_size=False)
        service.env['ocu.config']._schedule()
        self.env.cr.execute('SELECT id FROM ocu_job ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED')
        row = self.env.cr.fetchone()
        if not row:
            return
        job = service.browse(row[0])
        done = False
        try:
            with self.env.cr.savepoint():
                cfg = job._active_config()
                if job.work and not job.work[0].get('verify_stock'):
                    raise Issue('El proceso se preparó con la versión anterior. Vuelva a pulsar Actualizar.')
                if cfg.state == 'queued':
                    job._source(cfg)
                elif cfg.state == 'preparing':
                    job._prepare(cfg)
                elif cfg.state == 'running':
                    done = job._apply(cfg)
                else:
                    done = True
        except Exception as exc:
            cfg = job.config_id
            detail = reason(exc)
            if isinstance(exc, (AccessError, UserError)):
                detail = 'Revise los permisos de lectura y escritura del solicitante. ' + detail
            if cfg.state == 'running':
                detail += ' Puede haber cambios parciales. Revise el destino antes de volver a actualizar.'
            else:
                detail += ' No se han enviado cambios.'
            cfg._status(state='error', summary=(job.notes or '') + '\n' + detail)
            done = True
        if done:
            job.unlink()
        if service.search_count([]):
            self.env.ref(CRON).sudo()._trigger()
