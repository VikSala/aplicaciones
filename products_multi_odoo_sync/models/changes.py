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
    _name = 'opos.event'
    _description = 'Cambio pendiente de distribución'
    _log_access = False

    target_id = fields.Many2one('opos.target', ondelete='cascade', required=True, index=True)
    source_id = fields.Integer(required=True, index=True)
    author_id = fields.Integer(required=True)
    removed = fields.Boolean(default=False)


class Link(models.Model):
    _name = 'opos.link'
    _description = 'Identidad de producto en otra base'

    target_id = fields.Many2one('opos.target', required=True, ondelete='restrict', index=True)
    source_id = fields.Integer(required=True)
    remote_id = fields.Integer(required=True)
    stamp = fields.Char(required=True)
    codes = fields.Json(default=list)
    children = fields.Json(default=dict)
    _sql_constraints = [
        ('unique_src', 'unique(target_id,source_id)', 'Ya existe un vínculo de origen.'),
        ('unique_dst', 'unique(target_id,remote_id)', 'Esta ficha remota ya tiene otro vínculo.'),
    ]


class Template(models.Model):
    _inherit = 'product.template'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == 'form':
            _place_sync_button(arch, 'action_opos_sync')
        return arch, view

    opos_can_sync = fields.Boolean(compute='_compute_opos_can_sync')

    @api.depends_context('uid')
    def _compute_opos_can_sync(self):
        allowed = self._opos_authorized()
        for rec in self:
            rec.opos_can_sync = allowed

    @api.model
    def _opos_authorized(self):
        model = self.browse()
        return (self.env.user.has_group('base.group_user') and model.has_access('create')
                and model.has_access('write'))

    def _opos_allowed(self, company):
        self.ensure_one()
        p = self.sudo().with_context(active_test=False)
        return not p.company_id or p.company_id.id == company.id

    def _opos_mark(self, removed=False):
        if not self or not self.env.registry.ready:
            return
        targets = self.env['opos.target'].sudo().with_context(active_test=False).search([])
        if not targets:
            return
        data = [dict(target_id=t.id, source_id=p.id, author_id=self.env.uid, removed=removed)
                for p in self.sudo() for t in targets
                if not p.company_id or p.company_id.id == t.company_id.id]
        if data:
            self.env['opos.event'].sudo().with_context({}).create(data)

    @api.model_create_multi
    def create(self, vals_list):
        products = super().create(vals_list)
        products._opos_mark()
        return products

    def write(self, vals):
        result = super().write(vals)
        if vals:
            self._opos_mark()
        return result

    def unlink(self):
        self._opos_mark(removed=True)
        return super().unlink()

    def action_opos_sync(self):
        if not self._opos_authorized():
            raise AccessError('Necesita permisos de creación y modificación de productos.')
        if len(self) == 1:
            self.check_access('write')
        return dict(type='ir.actions.act_window', res_model='opos.wizard', view_mode='form',
                    name='Actualizar Odoos: Productos', target='new',
                    context={'default_template_id': self.id if len(self) == 1 else False})


class Variant(models.Model):
    _inherit = 'product.product'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == 'form':
            _place_sync_button(arch, 'action_opos_from_variant')
        return arch, view

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.sudo().mapped('product_tmpl_id')._opos_mark()
        return records

    def write(self, vals):
        result = super().write(vals)
        if vals:
            self.sudo().mapped('product_tmpl_id')._opos_mark()
        return result

    def unlink(self):
        templates = self.sudo().mapped('product_tmpl_id')
        result = super().unlink()
        templates.exists()._opos_mark()
        return result

    def action_opos_from_variant(self):
        self.ensure_one()
        self.check_access('write')
        return self.product_tmpl_id.action_opos_sync()


class Supplier(models.Model):
    _inherit = 'product.supplierinfo'

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows.sudo().mapped('product_tmpl_id')._opos_mark()
        return rows

    def write(self, vals):
        old = self.sudo().mapped('product_tmpl_id')
        result = super().write(vals)
        (old | self.sudo().mapped('product_tmpl_id')).exists()._opos_mark()
        return result

    def unlink(self):
        templates = self.sudo().mapped('product_tmpl_id')
        result = super().unlink()
        templates.exists()._opos_mark()
        return result


class AttributeLine(models.Model):
    _inherit = 'product.template.attribute.line'

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows.sudo().mapped('product_tmpl_id')._opos_mark()
        return rows

    def write(self, vals):
        old = self.sudo().mapped('product_tmpl_id')
        result = super().write(vals)
        (old | self.sudo().mapped('product_tmpl_id')).exists()._opos_mark()
        return result

    def unlink(self):
        templates = self.sudo().mapped('product_tmpl_id')
        result = super().unlink()
        templates.exists()._opos_mark()
        return result


class AttributePrice(models.Model):
    _inherit = 'product.template.attribute.value'

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows.sudo().mapped('attribute_line_id.product_tmpl_id')._opos_mark()
        return rows

    def write(self, vals):
        old = self.sudo().mapped('attribute_line_id.product_tmpl_id')
        result = super().write(vals)
        (old | self.sudo().mapped('attribute_line_id.product_tmpl_id')).exists()._opos_mark()
        return result

    def unlink(self):
        templates = self.sudo().mapped('attribute_line_id.product_tmpl_id')
        result = super().unlink()
        templates.exists()._opos_mark()
        return result
