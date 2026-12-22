import operator
from odoo import api, models, SUPERUSER_ID
from odoo.fields import Domain
from odoo.tools import SQL
from .circuit import GROUP

READER_GROUP = 'nexar_it_circuito_interno.group_reader'


def scope(env, path, company_field='company_id'):
    # sudo() keeps uid. Preserve visibility in elevated ORM computations.
    if env.uid == SUPERUSER_ID:
        return Domain.TRUE
    if env.user.has_group(READER_GROUP):
        return Domain(company_field, 'in', env.companies.ids)
    if env.user.has_group(GROUP):
        return Domain(path + '.user_id', '=', env.uid) | Domain(path, '=', False)
    return Domain(path, '=', False)


class MoveVisibility(models.Model):
    _inherit = 'account.move'

    def _search(self, domain, *args, **kwargs):
        return super()._search(Domain(domain) & scope(self.env, 'journal_id.ni_circuit_id'), *args, **kwargs)


class LineVisibility(models.Model):
    _inherit = 'account.move.line'

    def _search(self, domain, *args, **kwargs):
        return super()._search(Domain(domain) & scope(self.env, 'move_id.journal_id.ni_circuit_id'), *args, **kwargs)


class PaymentVisibility(models.Model):
    _inherit = 'account.payment'

    def _search(self, domain, *args, **kwargs):
        return super()._search(Domain(domain) & scope(self.env, 'journal_id.ni_circuit_id'), *args, **kwargs)


class AccountVisibility(models.Model):
    _inherit = 'account.account'

    def _search(self, domain, *args, **kwargs):
        if self.env.uid != SUPERUSER_ID and self.env.user.has_group(GROUP):
            return super()._search(Domain(domain) & Domain('company_ids', 'in', self.env.companies.ids)
                                   & Domain('ni_circuit_id', '=', False), *args, **kwargs)
        return super()._search(Domain(domain) & scope(self.env, 'ni_circuit_id', 'company_ids'), *args, **kwargs)


class JournalVisibility(models.Model):
    _inherit = 'account.journal'

    @api.model
    @api.readonly
    def web_search_read(self, domain, specification, offset=0, limit=None,
                        order=None, count_limit=None):
        # Do not prefetch last_statement_id on accounts outside the operator's
        # circuit. Keep the report selector and all underlying record rules intact.
        if (('kanban_dashboard' in specification or 'kanban_dashboard_graph' in specification)
                and self.env.user.has_group(GROUP)):
            domain = list(Domain(domain) & (
                Domain('type', 'not in', ['bank', 'cash', 'credit'])
                | Domain('ni_circuit_id.user_id', '=', self.env.uid)))
        return super().web_search_read(
            domain, specification, offset=offset, limit=limit, order=order,
            count_limit=count_limit)

    def _search(self, domain, *args, **kwargs):
        return super()._search(Domain(domain) & scope(self.env, 'ni_circuit_id'), *args, **kwargs)


class InvoiceAnalysis(models.Model):
    _inherit = 'account.invoice.report'

    def _where(self):
        result = super()._where()
        if self.env.uid == SUPERUSER_ID:
            return result
        if self.env.user.has_group(READER_GROUP):
            return SQL('%s AND move.company_id IN %s', result, tuple(self.env.companies.ids))
        clause = (SQL('(ci.user_id = %s OR j.ni_circuit_id IS NULL)', self.env.uid) if self.env.user.has_group(GROUP)
                  else SQL('j.ni_circuit_id IS NULL'))
        return SQL(
            '%s AND EXISTS (SELECT 1 FROM account_journal j '
            'LEFT JOIN nexar_internal_circuit ci ON ci.id = j.ni_circuit_id '
            'WHERE j.id = move.journal_id AND %s)', result, clause)


class Report(models.Model):
    _inherit = 'account.report'

    def _get_options_domain(self, options, date_scope):
        domain = super()._get_options_domain(options, date_scope)
        # User options cannot request another owner's circuit.
        return Domain(domain) & scope(self.env, 'move_id.journal_id.ni_circuit_id')


class Partner(models.Model):
    _inherit = 'res.partner'

    @api.depends_context('uid', 'company')
    def _credit_debit_get(self):
        return super()._credit_debit_get()

    @api.depends_context('uid', 'company')
    def _invoice_total(self):
        return super()._invoice_total()

    @api.depends_context('uid')
    def _compute_account_move_count(self):
        return super()._compute_account_move_count()

    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_supplier_invoice_count(self):
        return super()._compute_supplier_invoice_count()

    @api.depends_context('uid', 'company')
    def _compute_days_sales_outstanding(self):
        return super()._compute_days_sales_outstanding()

    def _asset_difference_search(self, account_type, comparison, operand):
        comparisons = {'<': operator.lt, '=': operator.eq, '>': operator.gt,
                       '>=': operator.ge, '<=': operator.le}
        if comparison not in comparisons or not isinstance(operand, (int, float)):
            return []
        rows = self.env['account.move.line'].sudo()._read_group([
            ('account_id.account_type', '=', account_type), ('account_id.active', '=', True),
            ('parent_state', '=', 'posted'),
            ('company_id', 'child_of', self.env.company.root_id.id),
        ], ['partner_id'], ['amount_residual:sum'])
        sign = -1 if account_type == 'liability_payable' else 1
        ids = [partner.id for partner, amount in rows
               if partner and comparisons[comparison](sign * amount, operand)]
        return [('id', 'in', ids)]
