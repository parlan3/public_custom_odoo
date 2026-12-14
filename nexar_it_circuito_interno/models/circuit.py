from odoo import api, fields, models, Command, SUPERUSER_ID, _
from odoo.exceptions import AccessError, ValidationError

GROUP = 'nexar_it_circuito_interno.group_operator'
ACCOUNT_SPECS = [
    ('cash_ars', '1.1.1.01.901', 'Caja interna ARS', 'asset_cash', 'ARS', False),
    ('cash_usd', '1.1.1.01.902', 'Caja interna USD', 'asset_cash', 'USD', False),
    ('receivable', '1.1.3.01.901', 'Clientes internos', 'asset_receivable', False, True),
    ('payable', '2.1.1.01.901', 'Proveedores internos', 'liability_payable', False, True),
    ('income', '4.1.1.01.901', 'Ingresos por ventas internas', 'income', False, False),
    ('expense', '5.1.1.01.901', 'Gastos por compras internas', 'expense', False, False),
    ('transfer', '1.1.1.09.901', 'Transferencias internas del circuito', 'asset_current', False, True),
    ('surplus', '9.1.1.01.901', 'Sobrantes de caja interna', 'income_other', False, False),
    ('shortage', '5.1.1.01.902', 'Faltantes de caja interna', 'expense', False, False),
    ('fx_gain', '9.1.1.01.902', 'Ganancia de cambio interna', 'income_other', False, False),
    ('fx_loss', '5.1.1.01.903', 'P\u00e9rdida de cambio interna', 'expense', False, False),
]
JOURNAL_SPECS = [
    ('INTV', 'Interno Ventas', 'sale', 'income', False),
    ('INTC', 'Interno Compras', 'purchase', 'expense', False),
    ('INARS', 'Interno Caja ARS', 'cash', 'cash_ars', 'ARS'),
    ('INUSD', 'Interno Caja USD', 'cash', 'cash_usd', 'USD'),
    ('INTAJ', 'Interno Ajustes', 'general', False, False),
    ('INTFX', 'Interno Diferencias de cambio', 'general', False, False),
]


class Circuit(models.Model):
    _name = 'nexar.internal.circuit'
    _description = 'Circuito interno'
    _check_company_auto = True

    name = fields.Char(string='Nombre', required=True)
    company_id = fields.Many2one('res.company', string='Compa\u00f1\u00eda', required=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', string='Usuario titular', required=True, ondelete='restrict')
    account_ids = fields.One2many('account.account', 'ni_circuit_id', string='Cuentas internas', readonly=True)
    journal_ids = fields.One2many('account.journal', 'ni_circuit_id', string='Diarios internos', readonly=True)
    cash_ars_account_id = fields.Many2one('account.account', string='Caja ARS compartida',
        domain="[('company_ids', 'in', [company_id]), ('account_type', '=', 'asset_cash'), ('ni_circuit_id', '=', False)]")
    cash_usd_account_id = fields.Many2one('account.account', string='Caja USD compartida',
        domain="[('company_ids', 'in', [company_id]), ('account_type', '=', 'asset_cash'), ('ni_circuit_id', '=', False)]")
    receivable_account_id = fields.Many2one('account.account', string='Clientes compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    payable_account_id = fields.Many2one('account.account', string='Proveedores compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    income_account_id = fields.Many2one('account.account', string='Ingresos compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    expense_account_id = fields.Many2one('account.account', string='Gastos compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    transfer_account_id = fields.Many2one('account.account', string='Transferencias compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    surplus_account_id = fields.Many2one('account.account', string='Sobrantes compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    shortage_account_id = fields.Many2one('account.account', string='Faltantes compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    fx_gain_account_id = fields.Many2one('account.account', string='Ganancia de cambio compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    fx_loss_account_id = fields.Many2one('account.account', string='Pérdida de cambio compartida', domain="[('company_ids', 'in', [company_id]), ('ni_circuit_id', '=', False)]")
    confirm_reclassify_existing = fields.Boolean(string='Confirmo reclasificar movimientos CDP existentes en esta base de pruebas')
    _company_unique = models.Constraint('UNIQUE(company_id)', 'La compa\u00f1\u00eda ya tiene un circuito.')

    def write(self, vals):
        if {'user_id', 'company_id'} & vals.keys():
            raise AccessError(_('El titular y la compa\u00f1\u00eda del circuito son fijos. Una transferencia requiere migraci\u00f3n.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Los circuitos se conservan junto con sus registros contables.'))

    def _account(self, role):
        self.ensure_one()
        account = self.env['account.account'].search([
            ('ni_circuit_id', '=', self.id), ('ni_role', '=', role),
        ])
        if len(account) != 1:
            raise ValidationError(_('Falta una cuenta \u00fanica del circuito para %s.', role))
        return account

    def _journal(self, code):
        self.ensure_one()
        return self.env['account.journal'].search([
            ('ni_circuit_id', '=', self.id), ('code', '=', code),
        ], limit=1)

    def action_apply_shared_cash_accounts(self):
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Se requieren permisos de Ajustes.'))
        self = self.sudo()
        company = self.company_id
        role_fields = {
            'cash_ars': self.cash_ars_account_id, 'cash_usd': self.cash_usd_account_id,
            'receivable': self.receivable_account_id, 'payable': self.payable_account_id,
            'income': self.income_account_id, 'expense': self.expense_account_id,
            'transfer': self.transfer_account_id, 'surplus': self.surplus_account_id,
            'shortage': self.shortage_account_id, 'fx_gain': self.fx_gain_account_id,
            'fx_loss': self.fx_loss_account_id,
        }
        old_accounts = {role: self._account(role) for role in role_fields}
        for role, target in role_fields.items():
            if (not target or company not in target.company_ids or target.ni_circuit_id
                    or not target.active or target.account_type != old_accounts[role].account_type):
                raise ValidationError(_('Elegí para cada función una cuenta activa de la misma compañía y del mismo tipo contable.'))
            if ('restricted_accounting' in target._fields and target.restricted_accounting):
                raise ValidationError(_('Las cuentas compartidas deben conservar el acceso fiscal habitual.'))
            if role == 'cash_usd' and target.currency_id.name != 'USD':
                raise ValidationError(_('La cuenta compartida de caja USD debe tener moneda USD.'))
            if role == 'cash_ars' and target.currency_id and target.currency_id.name != 'ARS':
                raise ValidationError(_('La cuenta compartida de caja ARS debe tener moneda ARS.'))
        if not self.confirm_reclassify_existing:
            raise ValidationError(_('Confirmá expresamente la reclasificación de los movimientos CDP existentes.'))

        # Preflight first: no existing line is touched unless every role is mapped.
        private_ids = self.account_ids.ids
        lines_model = self.env['account.move.line'].sudo()
        lines = lines_model.search([('account_id', 'in', private_ids)])
        foreign_lines = lines_model.search_count([
            ('account_id', 'in', private_ids), ('move_id.journal_id.ni_circuit_id', '!=', self.id),
        ])
        if foreign_lines:
            raise ValidationError(_('Hay apuntes ajenos al circuito en cuentas privadas CDP; la migración se canceló.'))
        changes = [(old_accounts[role].id, target.id) for role, target in role_fields.items()
                   if old_accounts[role].id != target.id]
        for old_id, new_id in changes:
            self.env.cr.execute('UPDATE account_move_line SET account_id = %s WHERE account_id = %s',
                                [new_id, old_id])
        if lines:
            lines.invalidate_recordset(['account_id'])
            lines.mapped('move_id').invalidate_recordset(['line_ids'])

        journal_accounts = {
            'INTV': self.income_account_id, 'INTC': self.expense_account_id,
            'INARS': self.cash_ars_account_id, 'INUSD': self.cash_usd_account_id,
        }
        for code, account in journal_accounts.items():
            journal = self._journal(code)
            if not journal:
                raise ValidationError(_('No existe el diario CDP %s.', code))
            values = {'default_account_id': account.id}
            if code in ('INARS', 'INUSD'):
                values.update(suspense_account_id=self.transfer_account_id.id,
                              profit_account_id=self.surplus_account_id.id,
                              loss_account_id=self.shortage_account_id.id)
            journal.sudo().write(values)
            if 'restricted_accounting' in journal._fields:
                journal.sudo().write({'restricted_accounting': True})
            if code in ('INARS', 'INUSD'):
                (journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids).sudo().write(
                    {'payment_account_id': account.id})
        if self.journal_ids and 'restricted_accounting' in self.journal_ids._fields:
            self.journal_ids.sudo().write({'restricted_accounting': True})
        vis_operator = self.env.ref(
            'nexar_it_visibilidad_contable.group_operator', raise_if_not_found=False)
        if vis_operator and vis_operator not in self.user_id.group_ids:
            self.user_id.sudo().write({'group_ids': [Command.link(vis_operator.id)]})
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Cuentas compartidas', 'message': 'Se actualizaron las cuentas CDP y los movimientos existentes de esta empresa.',
            'type': 'success', 'sticky': True,
        }}

    def _initialize_fresh(self):
        self.ensure_one()
        if self.env.uid != SUPERUSER_ID or self.journal_ids or self.account_ids:
            raise AccessError(_('Se requiere un circuito nuevo.'))
        company = self.company_id
        journals = self.env['account.journal'].with_company(company)
        specs = [('QAV', 'Ventas', 'sale', '0001'), ('QAC', 'Compras', 'purchase', 'BILL'),
                 ('QAARS', 'Caja ARS', 'cash', 'CAJA'), ('QAUSD', 'Caja USD', 'cash', 'CAJU'),
                 ('QAAJ', 'Ajustes', 'general', None), ('QAFX', 'Cambio', 'general', None)]
        if journals.with_context(active_test=False).search_count([
                ('company_id', '=', company.id), ('code', 'in', [x[0] for x in specs])]):
            raise ValidationError(_('Ya existe un diario QA en %s. No se adoptó ninguno.', company.name))
        if company.currency_id.name != 'ARS':
            raise ValidationError(_('Se requiere moneda base ARS.'))
        mapping = dict(fx_gain_account_id=company.income_currency_exchange_account_id.id,
                       fx_loss_account_id=company.expense_currency_exchange_account_id.id)
        if not all(mapping.values()):
            raise ValidationError(_('Faltan cuentas de cambio.'))
        for code, label, kind, source in specs:
            vals = dict(name='CDP QA ' + label, code=code, type=kind, company_id=company.id,
                        ni_circuit_id=self.id, l10n_latam_use_documents=False,
                        l10n_ar_afip_pos_number=0)
            if 'restricted_accounting' in journals._fields:
                vals['restricted_accounting'] = True
            if source:
                ref = journals.search([('company_id', '=', company.id), ('code', '=', source),
                                       ('type', '=', kind), ('ni_circuit_id', '=', False)])
                if len(ref) != 1 or not ref.default_account_id or ref.default_account_id.ni_circuit_id:
                    raise ValidationError(_('Revisá el diario de origen %s.', source))
                vals['default_account_id'] = ref.default_account_id.id
                role = {'QAV': 'income', 'QAC': 'expense', 'QAARS': 'cash_ars', 'QAUSD': 'cash_usd'}[code]
                mapping[role + '_account_id'] = ref.default_account_id.id
                if kind == 'cash':
                    currency = ref.currency_id or company.currency_id
                    if currency.name != code[2:]:
                        raise ValidationError(_('Moneda incompatible en %s.', source))
                    vals.update(currency_id=currency.id, suspense_account_id=ref.suspense_account_id.id,
                                profit_account_id=ref.profit_account_id.id, loss_account_id=ref.loss_account_id.id)
                    if code == 'QAARS':
                        mapping.update(transfer_account_id=ref.suspense_account_id.id,
                                       surplus_account_id=ref.profit_account_id.id,
                                       shortage_account_id=ref.loss_account_id.id)
            journal = journals.create(vals)
            if source and journal.default_account_id != ref.default_account_id:
                raise ValidationError(_('No se pudo compartir la cuenta de %s.', source))
            if kind == 'cash':
                for lines in (journal.inbound_payment_method_line_ids, journal.outbound_payment_method_line_ids):
                    if not lines or any(line.code != 'manual' for line in lines):
                        raise ValidationError(_('La caja QA requiere métodos manuales.'))
                    lines.write({'payment_account_id': journal.default_account_id.id})
        self.write(mapping)

    def _initialize(self):
        # Only invoked by the administrator wizard. No public sudo configuration method.
        self.ensure_one()
        if self.env.uid != SUPERUSER_ID:
            raise AccessError(_('La configuraci\u00f3n requiere el asistente de administraci\u00f3n.'))
        company = self.company_id
        accounts = self.env['account.account'].with_company(company)
        currencies = self.env['res.currency'].with_context(active_test=False)
        currency_map = {}
        for name in ('ARS', 'USD'):
            currency = currencies.search([('name', '=', name)], limit=1)
            if not currency:
                raise ValidationError(_('Falta la moneda %s.', name))
            if not currency.active:
                currency.active = True
            currency_map[name] = currency.id
        if company.currency_id.name != 'ARS':
            raise ValidationError(_('Esta configuraci\u00f3n est\u00e1 preparada para compa\u00f1\u00edas en ARS.'))
        for role, code, name, kind, currency, reconcile in ACCOUNT_SPECS:
            # Never claim an existing chart account for the private circuit. A shared
            # fiscal account may already contain posted entries and must remain
            # visible to ordinary accounting users. Reuse only this circuit's role;
            # otherwise create a private placeholder at a collision-free code.
            account = accounts.with_context(active_test=False).search([
                ('company_ids', 'in', company.ids), ('ni_circuit_id', '=', self.id),
                ('ni_role', '=', role),
            ])
            if len(account) > 1:
                raise ValidationError(_('La funci\u00f3n %s tiene varias cuentas del circuito.', role))
            account_code = account.code if account else code
            if not account:
                existing = accounts.with_context(active_test=False).search([
                    ('company_ids', 'in', company.ids), ('code', '=', code),
                ], limit=2)
                if len(existing) > 1:
                    raise ValidationError(_('C\u00f3digo duplicado %s.', code))
                if existing:
                    suffix = 1
                    while accounts.with_context(active_test=False).search_count([
                            ('company_ids', 'in', company.ids),
                            ('code', '=', f'{code}.NI{suffix}'),
                    ]):
                        suffix += 1
                    account_code = f'{code}.NI{suffix}'
            values = dict(name=name, code=account_code, account_type=kind,
                          company_ids=[Command.set(company.ids)],
                          ni_circuit_id=self.id, ni_role=role,
                          currency_id=currency_map.get(currency, False), reconcile=reconcile)
            if account:
                if (account.company_ids != company or account.account_type != kind or not account.active
                        or ('cdp_circuit_id' in account._fields and account.cdp_circuit_id)):
                    raise ValidationError(_('La cuenta %s requiere revisi\u00f3n antes de adoptarla.', code))
                account.write(values)
            else:
                accounts.create(values)
        journals = self.env['account.journal'].with_company(company)
        for code, name, kind, role, currency in JOURNAL_SPECS:
            journal = journals.with_context(active_test=False).search([
                ('company_id', '=', company.id), ('code', '=', code),
            ])
            if len(journal) > 1:
                raise ValidationError(_('Diario duplicado %s.', code))
            values = dict(name=name, code=code, type=kind, company_id=company.id,
                          ni_circuit_id=self.id, l10n_latam_use_documents=False,
                          l10n_ar_afip_pos_number=0, currency_id=currency_map.get(currency, False))
            if 'restricted_accounting' in journals._fields:
                values['restricted_accounting'] = True
            if role:
                values['default_account_id'] = self._account(role).id
            if kind == 'cash':
                values.update(suspense_account_id=self._account('transfer').id,
                              profit_account_id=self._account('surplus').id,
                              loss_account_id=self._account('shortage').id)
            if journal:
                if (journal.name != name or journal.type != kind or not journal.active
                        or (journal.ni_circuit_id and journal.ni_circuit_id != self)
                        or ('cdp_circuit_id' in journal._fields and journal.cdp_circuit_id)):
                    raise ValidationError(_('El diario %s requiere revisi\u00f3n antes de adoptarlo.', code))
                legacy_moves = self.env['account.move'].sudo().search([('journal_id', '=', journal.id)])
                if not journal.ni_circuit_id and legacy_moves:
                    if not self.env.context.get('ni_confirm_adopt_legacy_journals'):
                        raise ValidationError(_('El diario %s ya tiene movimientos. Confirm\u00e1 la migraci\u00f3n de historial interno.', code))
                    # Only adopt a journal explicitly reserved for this non-fiscal
                    # circuit. Never reclassify documents carrying Argentine fiscal
                    # metadata into a private journal.
                    if journal.l10n_latam_use_documents or journal.l10n_ar_afip_pos_number:
                        raise ValidationError(_('El diario %s tiene configuraci\u00f3n fiscal y no se puede adoptar.', code))
                    fiscal_fields = [field for field in (
                        'l10n_latam_document_type_id', 'l10n_ar_afip_auth_code',
                    ) if field in legacy_moves._fields]
                    for field in fiscal_fields:
                        if legacy_moves.filtered(field):
                            raise ValidationError(_('El diario %s contiene comprobantes con datos fiscales; no se migr\u00f3.', code))
                # Odoo rejects even unchanged localization fields on posted journals.
                # Preserve the validated fiscal settings and existing shared defaults.
                for key in ('l10n_latam_use_documents', 'l10n_ar_afip_pos_number',
                            'type', 'company_id', 'currency_id', 'code', 'name'):
                    current = journal[key]
                    if key in ('company_id', 'currency_id'):
                        current = current.id
                    if current == values[key]:
                        values.pop(key)
                if legacy_moves:
                    if 'l10n_latam_use_documents' in values or 'l10n_ar_afip_pos_number' in values:
                        raise ValidationError(_('No se puede cambiar la configuración fiscal de %s.', code))
                    if journal.default_account_id:
                        values.pop('default_account_id', None)
                journal.write(values)
            else:
                journal = journals.create(values)
            if kind == 'cash':
                methods = journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids
                if any(line.code != 'manual' for line in methods):
                    raise ValidationError(_('La caja interna requiere m\u00e9todos manuales exclusivamente.'))
                methods.write({'payment_account_id': journal.default_account_id.id})


class Setup(models.TransientModel):
    _name = 'nexar.internal.setup'
    _description = 'Configurar circuito interno'

    company_ids = fields.Many2many('res.company', required=True, string='Compa\u00f1\u00edas')
    user_id = fields.Many2one('res.users', required=True, string='Usuario titular',
                             domain=[('share', '=', False), ('active', '=', True)])
    acknowledge = fields.Boolean(string='Confirmo asignar el usuario exclusivamente al circuito interno')
    fresh_only = fields.Boolean(string='Crear diarios QA nuevos sin migrar historial')
    migrate_legacy = fields.Boolean(string='Reemplazar las reglas manuales de esta implementaci\u00f3n', default=False)
    confirm_adopt_legacy_journals = fields.Boolean(
        string='Confirmo adoptar el historial no fiscal de los diarios internos existentes en staging')

    def action_configure(self):
        self.ensure_one()
        if (not self.env.user.has_group('base.group_system')
                or not self.env.user.has_group('nexar_it_circuito_interno.group_menu')):
            raise AccessError(_('Se requieren permisos de Ajustes.'))
        if not self.acknowledge or not self.company_ids:
            raise ValidationError(_('Seleccion\u00e1 compa\u00f1\u00edas y confirm\u00e1 los permisos del titular.'))
        if self.company_ids - self.env.user.company_ids:
            raise AccessError(_('Seleccion\u00e1 compa\u00f1\u00edas permitidas para tu usuario.'))
        owner = self.user_id
        if (not owner.active or owner.share or owner == self.env.user or owner.id == SUPERUSER_ID
                or owner.has_group('base.group_system')
                or owner.has_group('nexar_it_circuito_interno.group_reader')):
            raise ValidationError(_('Us\u00e1 un usuario interno dedicado, sin administraci\u00f3n.'))
        cdp_group = self.env.ref('nexar_it_contabilidad_pruebas.group_operator', raise_if_not_found=False)
        if cdp_group and owner.has_group('nexar_it_contabilidad_pruebas.group_operator'):
            raise ValidationError(_('El titular del circuito independiente debe ser distinto del titular CDP.'))
        # Lock the selected companies to serialize repeated setup submissions.
        self.env.cr.execute('SELECT id FROM res_company WHERE id IN %s ORDER BY id FOR UPDATE',
                            [tuple(self.company_ids.ids)])
        admin = self.env['nexar.internal.circuit'].with_user(SUPERUSER_ID)
        existing = admin.search([])
        if self.fresh_only and (existing or self.migrate_legacy or self.confirm_adopt_legacy_journals):
            raise ValidationError(_('La creación QA exige circuitos nuevos y migración desactivada.'))
        if existing.filtered(lambda c: 'QAV' in c.journal_ids.mapped('code')):
            raise ValidationError(_('El circuito QA ya fue creado.'))
        if existing and (existing.user_id != owner or set(existing.company_id.ids) != set(self.company_ids.ids)):
            raise ValidationError(_('Ya hay otra selecci\u00f3n de titular o compa\u00f1\u00edas. Revis\u00e1 la migraci\u00f3n.'))
        for company in self.company_ids:
            circuit = existing.filtered(lambda c: c.company_id == company)
            if not circuit:
                circuit = admin.create(dict(name='Interno - ' + company.name,
                                            company_id=company.id, user_id=owner.id))
            if self.fresh_only:
                circuit._initialize_fresh()
                continue
            circuit.with_context(
                ni_confirm_adopt_legacy_journals=self.confirm_adopt_legacy_journals,
            )._initialize()
        circuits = admin.search([('company_id', 'in', self.company_ids.ids)])
        # Backfill existing chatter on adopted accounts/journals before enabling operation.
        move_model = self.env['account.move'].with_user(SUPERUSER_ID)
        payment_model = self.env['account.payment'].with_user(SUPERUSER_ID)
        legacy_moves = move_model.search([('journal_id', 'in', circuits.journal_ids.ids)])
        legacy_payments = payment_model.search([('journal_id', 'in', circuits.journal_ids.ids)])
        legacy_messages = self.env['mail.message'].with_user(SUPERUSER_ID).search([
            ('model', '=', 'account.move'), ('res_id', 'in', legacy_moves.ids),
        ])
        for model, records in [('account.account', circuits.account_ids),
                               ('account.journal', circuits.journal_ids),
                               ('account.move', legacy_moves),
                               ('account.payment', legacy_payments),
                               ('mail.message', legacy_messages)]:
            for link_model in ('ir.attachment', 'mail.message', 'mail.activity', 'mail.followers'):
                field = 'model' if link_model == 'mail.message' else 'res_model'
                links = self.env[link_model].with_user(SUPERUSER_ID).search([
                    (field, '=', model), ('res_id', 'in', records.ids)])
                links.write({'ni_user_id': owner.id})
        if legacy_moves:
            move_attachments = self.env['ir.attachment'].with_user(SUPERUSER_ID).search([
                '|',
                '&', ('res_model', '=', 'account.move'), ('res_id', 'in', legacy_moves.ids),
                '&', ('res_model', '=', 'mail.message'), ('res_id', 'in', legacy_messages.ids),
            ])
            if move_attachments:
                move_attachments.write({'public': False, 'access_token': False})
        if self.migrate_legacy:
            self._retire_legacy(circuits)
        owner_groups = [
            self.env.ref('base.group_user').id, self.env.ref('base.group_multi_company').id,
            self.env.ref(GROUP).id,
        ]
        restricted_operator = self.env.ref(
            'nexar_it_visibilidad_contable.group_operator', raise_if_not_found=False)
        if restricted_operator:
            owner_groups.append(restricted_operator.id)
        if self.fresh_only or owner.has_group('nexar_it_circuito_interno.group_menu'):
            owner_groups.append(self.env.ref('nexar_it_circuito_interno.group_menu').id)
        owner.sudo().write({
            'company_ids': [Command.set(self.company_ids.ids)],
            'company_id': self.company_ids.sorted('id')[0].id,
            'group_ids': [Command.set(owner_groups)],
        })
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Circuito interno', 'message': 'Configuraci\u00f3n aplicada. Ejecut\u00e1 las pruebas en staging.',
            'type': 'success', 'sticky': True,
        }}

    def _retire_legacy(self, circuits):
        # Only replace the eleven exact rules created for the previous manual setup.
        models_paths = {
            'account.account': 'id', 'account.journal': 'id', 'account.move': 'journal_id',
            'account.move.line': 'journal_id', 'account.payment': 'journal_id',
            'account.bank.statement': 'journal_id', 'account.bank.statement.line': 'journal_id',
            'account.invoice.report': 'journal_id', 'account.payment.method.line': 'journal_id',
            'account.partial.reconcile': 'debit_move_id.journal_id',
            'account.full.reconcile': 'reconciled_line_ids.journal_id',
        }
        journals = circuits.journal_ids.filtered(lambda j: j.code != 'INTFX')
        accounts = circuits.account_ids.filtered(lambda a: a.ni_role not in ('fx_gain', 'fx_loss'))
        for model, path in models_paths.items():
            rule = self.env['ir.rule'].sudo().search([
                ('name', '=', 'Circuito interno exclusivo / ' + model), ('active', '=', True),
            ])
            if not rule:
                continue
            ids = sorted((accounts if model == 'account.account' else journals).ids)
            paths = [path] + (['credit_move_id.journal_id'] if model == 'account.partial.reconcile' else [])
            expected = (f"{[(p, 'in', ids) for p in paths]!r} if user.id == {self.user_id.id} else "
                        f"{[(p, 'not in', ids) for p in paths]!r}")
            if len(rule) != 1 or rule.model_id.model != model or rule.domain_force != expected:
                raise ValidationError(_('La regla manual de %s difiere de la esperada. Revis\u00e1la.', model))
            rule.active = False
