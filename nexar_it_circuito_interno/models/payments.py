from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, ValidationError
from .accounting import protect_metadata, check_same_circuit
from .circuit import GROUP


class Payment(models.Model):
    _inherit = 'account.payment'
    ni_circuit_id = fields.Many2one(related='journal_id.ni_circuit_id', string='Circuito interno', store=True, index=True)
    ni_user_id = fields.Many2one(related='journal_id.ni_user_id', string='Usuario titular', store=True, index=True)

    @api.depends('journal_id', 'partner_id', 'partner_type')
    def _compute_destination_account_id(self):
        # Keep Odoo's company and partner receivable/payable account defaults.
        super()._compute_destination_account_id()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            protect_metadata(self.env, vals)
            if not self.env.su and self.env.user.has_group(GROUP):
                journal = self.env['account.journal'].browse(vals.get('journal_id') or self.env.context.get('default_journal_id'))
                if not journal.ni_circuit_id or journal.ni_user_id != self.env.user:
                    raise AccessError(_('El titular CDP solo puede crear pagos en sus diarios CDP.'))
        target = self.with_context(mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True) if self.env.user.has_group(GROUP) else self
        return super(Payment, target).create(vals_list)

    def _message_auto_subscribe_followers(self, updated_values, default_subtype_ids):
        if self.ni_circuit_id:
            return []
        return super()._message_auto_subscribe_followers(updated_values, default_subtype_ids)

    def message_subscribe(self, partner_ids=None, subtype_ids=None):
        if self.ni_circuit_id:
            raise AccessError(_('Los pagos internos no admiten suscriptores.'))
        return super().message_subscribe(partner_ids=partner_ids, subtype_ids=subtype_ids)

    def message_post(self, **kwargs):
        if self.ni_circuit_id:
            if kwargs.get('partner_ids'):
                raise AccessError(_('Los mensajes internos no admiten destinatarios.'))
            kwargs.update(message_type='comment', subtype_xmlid='mail.mt_note')
        return super().message_post(**kwargs)

    def write(self, vals):
        protect_metadata(self.env, vals)
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not p.ni_circuit_id or p.ni_user_id != self.env.user for p in self):
            raise AccessError(_('El titular CDP solo puede modificar pagos de su circuito.'))
        if 'journal_id' in vals:
            target = self.env['account.journal'].browse(vals['journal_id'])
            target.check_access('read')
            if any(p.ni_circuit_id != target.ni_circuit_id for p in self):
                raise ValidationError(_('No se pueden trasladar pagos entre circuitos.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not payment.ni_circuit_id or payment.ni_user_id != self.env.user for payment in self):
            raise AccessError(_('El titular CDP solo puede eliminar borradores de su circuito.'))
        return super().unlink()

    @api.constrains('journal_id', 'destination_account_id', 'outstanding_account_id',
                    'currency_id', 'payment_method_line_id')
    def _check_internal_payment(self):
        for payment in self:
            circuit = payment.journal_id.ni_circuit_id
            for account in payment.destination_account_id | payment.outstanding_account_id:
                if account.ni_circuit_id and account.ni_circuit_id != circuit:
                    raise ValidationError(_('El pago no puede usar cuentas privadas de otro circuito.'))
                if circuit and payment.company_id not in account.company_ids:
                    raise ValidationError(_('Las cuentas del pago deben pertenecer a la compañía del circuito.'))
            if circuit:
                if payment.currency_id != payment.journal_id.currency_id:
                    raise ValidationError(_('Eleg\u00ed la caja correspondiente a la moneda del pago.'))
                if payment.payment_method_line_id and payment.payment_method_line_id.code != 'manual':
                    raise ValidationError(_('Us\u00e1 un m\u00e9todo manual en el circuito interno.'))

    def action_post(self):
        self.check_access('write')
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not p.ni_circuit_id or p.ni_user_id != self.env.user for p in self):
            raise AccessError(_('El titular CDP solo puede confirmar pagos de su circuito.'))
        self._check_internal_payment()
        return super().action_post()


class MethodLine(models.Model):
    _inherit = 'account.payment.method.line'

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and self.env.user.has_group(GROUP):
            raise AccessError(_('El titular CDP no puede crear métodos de pago.'))
        return super().create(vals_list)

    @api.constrains('journal_id', 'payment_account_id', 'payment_method_id')
    def _check_internal_method(self):
        for line in self:
            # The native journal recompute temporarily detaches method lines.
            # There is no journal circuit to compare during that intermediate state.
            if not line.journal_id:
                continue
            circuit = line.journal_id.ni_circuit_id
            # Odoo populates payment methods with the company defaults during journal
            # creation. The setup replaces them before granting the operator group.
            if circuit and line.env.su:
                continue
            if line.payment_account_id and line.payment_account_id.ni_circuit_id and line.payment_account_id.ni_circuit_id != circuit:
                raise ValidationError(_('El m\u00e9todo de pago no puede usar una cuenta privada de otro circuito.'))
            if (circuit and line.payment_account_id
                    and line.journal_id.company_id not in line.payment_account_id.company_ids):
                raise ValidationError(_('La cuenta del m\u00e9todo de pago debe pertenecer a la compa\u00f1\u00eda.'))
            if circuit and line.code != 'manual':
                raise ValidationError(_('El circuito requiere pagos manuales.'))

    def write(self, vals):
        if not self.env.su and self.env.user.has_group(GROUP):
            raise AccessError(_('El titular CDP no puede modificar métodos de pago.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.su and self.env.user.has_group(GROUP):
            raise AccessError(_('El titular CDP no puede eliminar métodos de pago.'))
        return super().unlink()


class Register(models.TransientModel):
    _inherit = 'account.payment.register'

    @api.depends('payment_type', 'company_id', 'can_edit_wizard', 'line_ids')
    def _compute_available_journal_ids(self):
        super()._compute_available_journal_ids()
        for wizard in self:
            circuit = check_same_circuit(wizard.line_ids)
            wizard.available_journal_ids = wizard.available_journal_ids.filtered(
                lambda journal: journal.ni_circuit_id == circuit)

    def action_create_payments(self):
        self.line_ids.check_access('write')
        circuit = check_same_circuit(self.line_ids)
        if self.journal_id.ni_circuit_id != circuit:
            raise ValidationError(_('Eleg\u00ed una caja del mismo circuito.'))
        # The generic wizard can inherit the last counterparty's move prefix.
        # Open the same local receipt/order form used by the invoice Pay button.
        if circuit and self.journal_id.use_receiptbook:
            bills = self.line_ids.move_id
            if len(bills) != 1 or bills.move_type not in ('out_invoice', 'in_invoice'):
                raise ValidationError(_('Registrá el cobro o pago desde una factura CDP por vez.'))
            action = bills.action_register_payment()
            if not isinstance(action, dict) or action.get('res_model') != 'account.payment':
                raise ValidationError(_('Falta el formulario de cobros y pagos con talonario.'))
            defaults = dict(action.get('context') or {})
            defaults.update(default_journal_id=self.journal_id.id,
                            default_payment_method_line_id=self.payment_method_line_id.id,
                            default_currency_id=self.currency_id.id,
                            default_date=self.payment_date,
                            default_amount=self.amount)
            if self.communication:
                defaults['default_memo'] = self.communication
            return dict(action, context=defaults)
        return super().action_create_payments()


class Partial(models.Model):
    _inherit = 'account.partial.reconcile'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            ids = [vals.get(key) or self.env.context.get('default_' + key)
                   for key in ('debit_move_id', 'credit_move_id')]
            lines = self.env['account.move.line'].browse([i for i in ids if i])
            lines.check_access('write')
            if not self.env.su and self.env.user.has_group(GROUP) and any(
                    not line.ni_circuit_id or line.ni_user_id != self.env.user for line in lines):
                raise AccessError(_('El titular CDP solo puede conciliar apuntes de su circuito.'))
            check_same_circuit(lines)
        return super().create(vals_list)

    def unlink(self):
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not line.ni_circuit_id or line.ni_user_id != self.env.user
                for line in (self.debit_move_id | self.credit_move_id)):
            raise AccessError(_('El titular CDP solo puede deshacer conciliaciones de su circuito.'))
        return super().unlink()

    def write(self, vals):
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not line.ni_circuit_id or line.ni_user_id != self.env.user
                for line in (self.debit_move_id | self.credit_move_id)):
            raise AccessError(_('El titular CDP no puede modificar conciliaciones fiscales.'))
        return super().write(vals)

    @api.constrains('debit_move_id', 'credit_move_id')
    def _check_internal_partial(self):
        for rec in self:
            check_same_circuit(rec.debit_move_id | rec.credit_move_id)


class Full(models.Model):
    _inherit = 'account.full.reconcile'
    ni_circuit_id = fields.Many2one('nexar.internal.circuit', string='Circuito interno', readonly=True, copy=False, index=True, ondelete='restrict')
    ni_user_id = fields.Many2one(related='ni_circuit_id.user_id', string='Usuario titular', store=True, index=True)

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            protect_metadata(self.env, vals)
            ids = []
            for command in vals.get('reconciled_line_ids', []):
                if command[0] == Command.LINK:
                    ids.append(command[1])
                elif command[0] == Command.SET:
                    ids = list(command[2])
                else:
                    raise ValidationError(_('Concili\u00e1 apuntes existentes.'))
            lines = self.env['account.move.line'].browse(ids)
            lines.check_access('write')
            if not self.env.su and self.env.user.has_group(GROUP) and any(
                    not line.ni_circuit_id or line.ni_user_id != self.env.user for line in lines):
                raise AccessError(_('El titular CDP solo puede conciliar apuntes de su circuito.'))
            circuit = check_same_circuit(lines)
            prepared.append(dict(vals, ni_circuit_id=circuit.id or False))
        return super().create(prepared)

    def write(self, vals):
        protect_metadata(self.env, vals)
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not line.ni_circuit_id or line.ni_user_id != self.env.user
                for line in self.mapped('reconciled_line_ids')):
            raise AccessError(_('El titular CDP no puede modificar conciliaciones fiscales.'))
        if {'reconciled_line_ids', 'partial_reconcile_ids'} & vals.keys():
            raise AccessError(_('Las conciliaciones completas se generan desde sus apuntes.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.su and self.env.user.has_group(GROUP) and any(
                not line.ni_circuit_id or line.ni_user_id != self.env.user
                for line in self.mapped('reconciled_line_ids')):
            raise AccessError(_('El titular CDP solo puede deshacer conciliaciones de su circuito.'))
        return super().unlink()
