from odoo import api, models, SUPERUSER_ID, _
from odoo.exceptions import AccessError
from .visibility import READER_GROUP


class ManagementReadOnly(models.AbstractModel):
    _name = 'nexar.internal.management.readonly'
    _description = 'Protección de consulta gerencial'

    def _ni_deny_reader_mutation(self):
        if self.env.uid != SUPERUSER_ID and self.env.user.has_group(READER_GROUP):
            raise AccessError(_('El perfil de Gerencia solo permite consultar y generar informes. No puede modificar datos contables.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._ni_deny_reader_mutation()
        return super().create(vals_list)

    def write(self, vals):
        self._ni_deny_reader_mutation()
        return super().write(vals)

    def unlink(self):
        self._ni_deny_reader_mutation()
        return super().unlink()


class ReadOnlyAccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'nexar.internal.management.readonly']


class ReadOnlyAccountMoveLine(models.Model):
    _name = 'account.move.line'
    _inherit = ['account.move.line', 'nexar.internal.management.readonly']


class ReadOnlyAccountPayment(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'nexar.internal.management.readonly']


class ReadOnlyAccountAccount(models.Model):
    _name = 'account.account'
    _inherit = ['account.account', 'nexar.internal.management.readonly']


class ReadOnlyAccountJournal(models.Model):
    _name = 'account.journal'
    _inherit = ['account.journal', 'nexar.internal.management.readonly']


class ReadOnlyAccountBankStatement(models.Model):
    _name = 'account.bank.statement'
    _inherit = ['account.bank.statement', 'nexar.internal.management.readonly']


class ReadOnlyAccountBankStatementLine(models.Model):
    _name = 'account.bank.statement.line'
    _inherit = ['account.bank.statement.line', 'nexar.internal.management.readonly']


class ReadOnlyAccountPaymentMethodLine(models.Model):
    _name = 'account.payment.method.line'
    _inherit = ['account.payment.method.line', 'nexar.internal.management.readonly']


class ReadOnlyAccountPartialReconcile(models.Model):
    _name = 'account.partial.reconcile'
    _inherit = ['account.partial.reconcile', 'nexar.internal.management.readonly']


class ReadOnlyAccountFullReconcile(models.Model):
    _name = 'account.full.reconcile'
    _inherit = ['account.full.reconcile', 'nexar.internal.management.readonly']


class ReadOnlyAccountTax(models.Model):
    _name = 'account.tax'
    _inherit = ['account.tax', 'nexar.internal.management.readonly']


class ReadOnlyAccountTaxGroup(models.Model):
    _name = 'account.tax.group'
    _inherit = ['account.tax.group', 'nexar.internal.management.readonly']


class ReadOnlyAccountFiscalPosition(models.Model):
    _name = 'account.fiscal.position'
    _inherit = ['account.fiscal.position', 'nexar.internal.management.readonly']


class ReadOnlyAccountPaymentTerm(models.Model):
    _name = 'account.payment.term'
    _inherit = ['account.payment.term', 'nexar.internal.management.readonly']


class ReadOnlyAccountReport(models.Model):
    _name = 'account.report'
    _inherit = ['account.report', 'nexar.internal.management.readonly']


class ReadOnlyResPartner(models.Model):
    _name = 'res.partner'
    _inherit = ['res.partner', 'nexar.internal.management.readonly']


class ReadOnlyResCompany(models.Model):
    _name = 'res.company'
    _inherit = ['res.company', 'nexar.internal.management.readonly']


class ReadOnlyResCurrency(models.Model):
    _name = 'res.currency'
    _inherit = ['res.currency', 'nexar.internal.management.readonly']


class ReadOnlyResCurrencyRate(models.Model):
    _name = 'res.currency.rate'
    _inherit = ['res.currency.rate', 'nexar.internal.management.readonly']
