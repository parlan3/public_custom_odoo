from datetime import date
from odoo import models
from odoo.fields import Domain


class MoveDuplicateReference(models.Model):
    _inherit = 'account.move'

    def _fetch_duplicate_reference(self, matching_states=('draft', 'posted')):
        # Native SQL collects candidates outside the user's scope before checking
        # access. Fetch candidates through ORM so privacy applies before reading.
        result = {}
        for move in self:
            if move.move_type not in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund'):
                continue
            domain = Domain([
                ('company_id', '=', move.company_id.id),
                ('id', '!=', move._origin.id or 0),
                ('state', 'in', list(matching_states)),
                ('move_type', '=', move.move_type),
                ('currency_id', '=', move.currency_id.id),
            ])
            partner = Domain('commercial_partner_id', '=', move.commercial_partner_id.id or False)
            if not move.commercial_partner_id:
                partner = Domain('state', '=', 'draft')
            domain &= partner
            amount = move.amount_total if move.id else (move.tax_totals or {}).get('total_amount_currency', 0)
            same_amount_date = Domain([('amount_total', '=', amount),
                                       ('invoice_date', '=', move.invoice_date or False)])
            if move.move_type.startswith('out_'):
                # SQL equality does not match null dates.
                condition = same_amount_date if move.invoice_date else Domain.FALSE
            else:
                same_ref = Domain('ref', '=', move.ref) if move.ref else Domain.FALSE
                if move.invoice_date:
                    year = move.invoice_date.year
                    same_ref &= Domain('invoice_date', '=', False) | Domain([
                        ('invoice_date', '>=', date(year, 1, 1)),
                        ('invoice_date', '<', date(year + 1, 1, 1))])
                amount_match = same_amount_date if amount and move.invoice_date and move.commercial_partner_id else Domain.FALSE
                condition = same_ref | amount_match
            result[move._origin] = self.env['account.move'].search(domain & condition)
        return result
