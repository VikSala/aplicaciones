from odoo import api, fields, models
from odoo.exceptions import AccessError


def _place_sync_button(arch, action):
    """Handle a form that had no header when the inherited XML was applied."""
    button = arch.find(f"./sheet/button[@name='{action}']")
    if button is None:
        return
    header = arch.find('header')
    if header is None:
        header = arch.makeelement('header')
        for attr in ('groups', 'invisible'):
            if button.get(attr):
                header.set(attr, button.get(attr))
        button.getparent().addprevious(header)
    header.append(button)


class Event(models.Model):
    _name = 'ocos.event'
    _description = 'Cambio pendiente de distribución'
    _log_access = False

    target_id = fields.Many2one('ocos.target', ondelete='cascade', required=True, index=True)
    source_id = fields.Integer(required=True, index=True)
    author_id = fields.Integer(required=True)
    removed = fields.Boolean(default=False)


class Link(models.Model):
    _name = 'ocos.link'
    _description = 'Identidad de contacto en otra base'

    target_id = fields.Many2one('ocos.target', required=True, ondelete='restrict', index=True)
    source_id = fields.Integer(required=True)
    remote_id = fields.Integer(required=True)
    stamp = fields.Char(required=True)
    banks = fields.Json(default=dict)
    _sql_constraints = [
        ('unique_src', 'unique(target_id,source_id)', 'Ya existe un vínculo de origen.'),
        ('unique_dst', 'unique(target_id,remote_id)', 'Esta ficha remota ya tiene otro vínculo.'),
    ]


class Partner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == 'form':
            _place_sync_button(arch, 'action_ocos_sync')
        return arch, view

    ocos_can_sync = fields.Boolean(compute='_compute_ocos_can_sync')

    @api.depends_context('uid')
    def _compute_ocos_can_sync(self):
        allowed = self._ocos_authorized()
        for rec in self:
            rec.ocos_can_sync = allowed

    @api.model
    def _ocos_authorized(self):
        model = self.browse()
        return (self.env.user.has_group('base.group_user') and model.has_access('create')
                and model.has_access('write'))

    def _ocos_allowed(self, company):
        self.ensure_one()
        p = self.sudo().with_context(active_test=False)
        return (p.type != 'private' and (not p.company_id or p.company_id.id == company.id)
                and not p.user_ids and not p.env['res.company'].search_count([('partner_id', '=', p.id)]))

    def _ocos_mark(self, removed=False):
        if not self or not self.env.registry.ready:
            return
        targets = self.env['ocos.target'].sudo().with_context(active_test=False).search([])
        if not targets:
            return
        data = [dict(target_id=t.id, source_id=p.id, author_id=self.env.uid, removed=removed)
                for p in self.sudo() for t in targets
                if not p.company_id or p.company_id.id == t.company_id.id]
        if data:
            self.env['ocos.event'].sudo().with_context({}).create(data)

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners._ocos_mark()
        return partners

    def write(self, vals):
        result = super().write(vals)
        if vals:
            self._ocos_mark()
        return result

    def unlink(self):
        self._ocos_mark(removed=True)
        return super().unlink()

    def action_ocos_sync(self):
        if not self._ocos_authorized():
            raise AccessError('Necesita permisos de creación y modificación de contactos.')
        if len(self) == 1:
            self.check_access('write')
        return dict(type='ir.actions.act_window', res_model='ocos.wizard', view_mode='form',
                    name='Actualizar Odoos: Contactos', target='new',
                    context={'default_partner_id': self.id if len(self) == 1 else False})


class PartnerBank(models.Model):
    _inherit = 'res.partner.bank'

    @api.model_create_multi
    def create(self, vals_list):
        accounts = super().create(vals_list)
        accounts.sudo().mapped('partner_id')._ocos_mark()
        return accounts

    def write(self, vals):
        old = self.sudo().mapped('partner_id')
        result = super().write(vals)
        (old | self.sudo().mapped('partner_id'))._ocos_mark()
        return result

    def unlink(self):
        partners = self.sudo().mapped('partner_id')
        result = super().unlink()
        partners.exists()._ocos_mark()
        return result
