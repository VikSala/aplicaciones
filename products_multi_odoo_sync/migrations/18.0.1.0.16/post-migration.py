from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    configs = env['opos.config'].search([])
    for cfg in configs:
        previous = env['opos.run'].search([
            ('company_id', '=', cfg.company_id.id), ('automatic', '=', True),
            ('preview', '=', False), ('mode', '=', 'pending'),
        ], order='started desc, id desc', limit=1)
        if previous:
            cfg.last_auto_at = previous.started
    # Replace the previous interval deadlines, including already overdue ones.
    configs._compute_next_run()
