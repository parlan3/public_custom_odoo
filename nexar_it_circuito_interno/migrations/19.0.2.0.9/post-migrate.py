from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    if env['ir.config_parameter'].get_param('database.is_neutralized') != 'true':
        return
    action = env.ref('account.open_account_journal_dashboard_kanban', raise_if_not_found=False)
    previous = ("['|', ('type','not in',['bank','cash','credit']), "
                "('ni_circuit_id.user_id','=',uid)] if uid == 6 else []")
    if action and action.res_model == 'account.journal' and action.domain == previous:
        action.write({'domain': '[]'})
