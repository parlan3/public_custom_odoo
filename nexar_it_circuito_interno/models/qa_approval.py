"""Approval policy for simulated supplier payments in neutralized QA databases."""
from odoo import fields, models, _
from odoo.exceptions import ValidationError


class PaymentQA(models.Model):
    _inherit = 'account.payment'

    def _ni_qa_supplier_payment(self):
        self.ensure_one()
        journal = self.journal_id
        circuit = journal.ni_circuit_id
        if not (circuit and journal.type == 'cash' and journal.code in ('QAARS', 'QAUSD')
                and journal.company_id == self.company_id == circuit.company_id
                and self.payment_type == 'outbound' and self.partner_type == 'supplier'
                and not self.paired_internal_transfer_payment_id):
            return False
        if self.env['ir.config_parameter'].sudo().get_param('database.is_neutralized') != 'true':
            return False
        lines = self.to_pay_move_line_ids
        return bool(lines) and all(
            line.company_id == self.company_id and line.move_id.move_type == 'in_invoice'
            and line.move_id.journal_id.ni_circuit_id == circuit
            and line.move_id.journal_id.code == 'QAC' for line in lines)

    # Extend the stored flag's dependencies without replacing the vendor compute.
    ea_approval_required = fields.Boolean(depends=[
        'payment_type', 'partner_type', 'paired_internal_transfer_payment_id',
        'amount_company_currency_signed', 'company_id.ea_require_payment_approval',
        'company_id.ea_payment_approval_threshold', 'journal_id',
        'to_pay_move_line_ids', 'to_pay_move_line_ids.move_id.journal_id',
    ])

    def _compute_field_value(self, field):
        if field.name != 'ea_approval_required':
            return super()._compute_field_value(field)
        exempt = self.filtered(lambda p: p._ni_qa_supplier_payment())
        regular = self - exempt
        if regular:
            super(PaymentQA, regular)._compute_field_value(field)
        for payment in exempt:
            payment.ea_approval_required = False

    def _ea_schedule_approval_activity(self, *args, **kwargs):
        regular = self - self.filtered(lambda p: p._ni_qa_supplier_payment())
        if regular:
            return super(PaymentQA, regular)._ea_schedule_approval_activity(*args, **kwargs)

    def action_post(self):
        if self.env['ir.config_parameter'].sudo().get_param('database.is_neutralized') != 'true':
            return super().action_post()
        for payment in self:
            if payment.journal_id.ni_circuit_id and payment.journal_id.code in ('QAARS', 'QAUSD'):
                if payment.payment_type == 'outbound' and payment.partner_type == 'supplier':
                    if not payment._ni_qa_supplier_payment() or payment.ea_approval_required:
                        raise ValidationError(_('Verificá la factura QA y el requisito de aprobación.'))
        return super().action_post()
