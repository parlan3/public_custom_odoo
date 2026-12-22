from odoo import Command, fields, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import SQL
import base64
import csv
import io


@tagged('post_install', '-at_install')
class TestInternalCircuit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        admin = cls.env['res.company'].with_user(SUPERUSER_ID)
        ars = cls.env.ref('base.ARS')
        usd = cls.env.ref('base.USD')
        (ars | usd).active = True
        cls.companies = admin.create([
            {'name': 'NI QA ' + str(i), 'currency_id': ars.id,
             'country_id': cls.env.ref('base.ar').id}
            for i in range(4)
        ])
        cls.owner = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'NI QA titular', 'login': 'ni_qa_owner',
            'company_id': cls.companies[0].id, 'company_ids': [Command.set(cls.companies.ids)],
            'group_ids': [Command.set([cls.env.ref('base.group_user').id,
                                      cls.env.ref('base.group_multi_company').id,
                                      cls.env.ref('nexar_it_circuito_interno.group_operator').id])],
        })
        cls.other = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'NI QA contador habitual', 'login': 'ni_qa_other',
            'company_id': cls.companies[0].id, 'company_ids': [Command.set(cls.companies.ids)],
            'group_ids': [Command.set([cls.env.ref('base.group_user').id,
                                      cls.env.ref('base.group_multi_company').id,
                                      cls.env.ref('account.group_account_user').id])],
        })
        cls.circuits = cls.env['nexar.internal.circuit'].with_user(SUPERUSER_ID)
        for company in cls.companies:
            circuit = cls.circuits.create({'name': company.name, 'company_id': company.id,
                                           'user_id': cls.owner.id})
            circuit._initialize()
            cls.circuits |= circuit
            cls.env['res.currency.rate'].create([
                {'currency_id': usd.id, 'company_id': company.id, 'name': '2026-11-01', 'rate': 0.001},
                {'currency_id': usd.id, 'company_id': company.id, 'name': '2026-11-02', 'rate': 0.0008},
            ])
        cls.partner = cls.env['res.partner'].create({'name': 'NI QA cliente proveedor'})
        cls.ars, cls.usd = ars, usd

    def test_dashboard_filters_operator_only(self):
        company = self.companies[0]
        journals = self.env['account.journal'].with_company(company)
        cash = journals.create({'name': 'Ordinary cash', 'type': 'cash',
                                'code': 'REG01', 'company_id': company.id})
        mine = self.circuits.filtered(lambda c: c.company_id == company)._journal('INARS')
        domain = [('id', 'in', (cash | mine).ids)]
        def visible(user, dashboard):
            spec = {'code': {}}
            if dashboard:
                spec['kanban_dashboard'] = {}
            rows = journals.with_user(user).with_context(
                allowed_company_ids=company.ids).web_search_read(domain, spec)
            return {row['id'] for row in rows['records']}
        self.assertEqual(visible(self.owner, True), {mine.id})
        self.assertIn(cash.id, visible(self.owner, False))
        self.assertEqual(visible(self.other, True), {cash.id})

    def invoice(self, circuit, kind='out_invoice', currency=None):
        owner_env = self.env['account.move'].with_user(self.owner).with_context(
            allowed_company_ids=circuit.company_id.ids)
        return owner_env.create({
            'move_type': kind,
            'journal_id': circuit._journal('INTV' if kind == 'out_invoice' else 'INTC').id,
            'partner_id': self.partner.id, 'currency_id': (currency or self.ars).id,
            'invoice_date': '2026-11-01', 'date': '2026-11-01',
            'invoice_line_ids': [Command.create({
                'name': 'QA interno', 'quantity': 1, 'price_unit': 100,
            })],
        })

    def pay(self, invoice, circuit, currency):
        wizard = self.env['account.payment.register'].with_user(self.owner).with_context(
            allowed_company_ids=circuit.company_id.ids,
            active_model='account.move', active_ids=invoice.ids,
        ).create({
            'journal_id': circuit._journal('INUSD' if currency == self.usd else 'INARS').id,
            'payment_date': '2026-11-02', 'amount': 100,
        })
        wizard.action_create_payments()
        invoice.invalidate_recordset()
        self.assertEqual(invoice.amount_residual, 0)
        self.assertEqual(invoice.payment_state, 'paid')

    def test_sale_purchase_ars_usd_four_companies(self):
        for circuit in self.circuits:
            for kind in ('out_invoice', 'in_invoice'):
                for currency in (self.ars, self.usd):
                    with self.subTest(company=circuit.company_id.name, kind=kind, currency=currency.name):
                        invoice = self.invoice(circuit, kind, currency)
                        invoice.action_post()
                        self.assertEqual(invoice.amount_total, 100)
                        self.assertFalse(invoice.line_ids.tax_ids)
                        self.assertTrue(all(l.account_id.ni_circuit_id == circuit for l in invoice.line_ids))
                        self.pay(invoice, circuit, currency)
                        fx = self.env['account.move'].with_user(SUPERUSER_ID).search([
                            ('journal_id', '=', circuit._journal('INTFX').id), ('state', '=', 'posted')])
                        if currency == self.usd:
                            self.assertTrue(fx)
                            self.assertTrue(all(l.account_id.ni_circuit_id == circuit for l in fx.line_ids))

    def test_defaults_do_not_read_partner_accounts(self):
        circuit = self.circuits[0]
        ordinary = self.env['account.account'].with_user(SUPERUSER_ID).with_company(circuit.company_id).create({
            'name': 'NI QA cuenta habitual', 'code': 'QAORD001', 'account_type': 'asset_receivable',
            'company_ids': [Command.set(circuit.company_id.ids)], 'reconcile': True})
        self.partner.with_company(circuit.company_id).property_account_receivable_id = ordinary
        invoice = self.invoice(circuit)
        self.assertEqual(invoice.line_ids.filtered(lambda l: l.display_type == 'payment_term').account_id,
                         circuit._account('receivable'))
        self.assertEqual(self.partner.with_company(circuit.company_id).property_account_receivable_id, ordinary)

    def test_private_read_export_aggregate_and_sudo(self):
        invoice = self.invoice(self.circuits[0])
        invoice.action_post()
        for model, records in [('account.move', invoice), ('account.move.line', invoice.line_ids),
                               ('account.account', invoice.line_ids.account_id),
                               ('account.journal', invoice.journal_id)]:
            hidden = records.with_user(self.other)
            self.assertFalse(hidden.search([('id', 'in', records.ids)]))
            self.assertFalse(hidden.sudo().search([('id', 'in', records.ids)]))
            with self.assertRaises(AccessError), self.cr.savepoint():
                hidden.read(['display_name'])
            with self.assertRaises(AccessError), self.cr.savepoint():
                hidden.export_data(['display_name'])
        self.assertFalse(self.env['account.invoice.report'].with_user(self.other).sudo().search([
            ('move_id', '=', invoice.id)]))
        partner = self.partner.with_user(self.other).with_company(self.circuits[0].company_id)
        self.assertEqual(partner.credit, 0)
        self.assertEqual(partner.total_invoiced, 0)

    def test_cross_company_and_classification(self):
        a, b = self.circuits[:2]
        invoice = self.invoice(a)
        for vals in [{'ni_circuit_id': b.id}, {'journal_id': b._journal('INTV').id}]:
            with self.assertRaises((AccessError, ValidationError)), self.cr.savepoint():
                invoice.write(vals)
        with self.assertRaises((AccessError, ValidationError)), self.cr.savepoint():
            invoice.invoice_line_ids.write({'account_id': b._account('income').id})
        with self.assertRaises(AccessError):
            invoice._portal_ensure_token()

    def test_setup_idempotent(self):
        circuit = self.circuits[0]
        accounts, journals = circuit.account_ids.ids, circuit.journal_ids.ids
        circuit._initialize()
        self.assertEqual(circuit.account_ids.ids, accounts)
        self.assertEqual(circuit.journal_ids.ids, journals)

    def test_initialize_preserves_existing_posted_chart_account(self):
        company = self.env['res.company'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA cuenta fiscal existente',
            'currency_id': self.ars.id,
            'country_id': self.env.ref('base.ar').id,
        })
        account_model = self.env['account.account'].with_user(SUPERUSER_ID).with_company(company)
        fiscal_cash = account_model.create({
            'name': 'Caja interna ARS', 'code': '1.1.1.01.901',
            'account_type': 'asset_cash', 'company_ids': [Command.set(company.ids)],
        })
        offset = account_model.create({
            'name': 'NI QA contrapartida', 'code': 'NIQAOFFSET',
            'account_type': 'income', 'company_ids': [Command.set(company.ids)],
        })
        journal = self.env['account.journal'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA asiento fiscal', 'code': 'NIQA', 'type': 'general',
            'company_id': company.id,
        })
        move = self.env['account.move'].with_user(SUPERUSER_ID).create({
            'move_type': 'entry', 'journal_id': journal.id, 'date': '2026-11-01',
            'line_ids': [
                Command.create({'name': 'Apunte previo', 'account_id': fiscal_cash.id, 'debit': 100}),
                Command.create({'name': 'Contrapartida', 'account_id': offset.id, 'credit': 100}),
            ],
        })
        move.action_post()
        circuit = self.circuits.create({
            'name': company.name, 'company_id': company.id, 'user_id': self.owner.id,
        })

        circuit._initialize()

        private_cash = circuit._account('cash_ars')
        self.assertNotEqual(private_cash, fiscal_cash)
        self.assertEqual(private_cash.code, '1.1.1.01.901.NI1')
        self.assertFalse(fiscal_cash.ni_circuit_id)
        self.assertEqual(fiscal_cash.code, '1.1.1.01.901')
        self.assertEqual(move.line_ids.filtered(lambda line: line.account_id == fiscal_cash).debit, 100)

    def test_initialize_adopts_legacy_internal_journal_only_after_confirmation(self):
        company = self.env['res.company'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA diario interno previo',
            'currency_id': self.ars.id,
            'country_id': self.env.ref('base.ar').id,
        })
        self.other.with_user(SUPERUSER_ID).write({'company_ids': [Command.link(company.id)]})
        accounts = self.env['account.account'].with_user(SUPERUSER_ID).with_company(company)
        receivable = accounts.create({
            'name': 'NI QA clientes previos', 'code': 'NIQAREC001',
            'account_type': 'asset_receivable', 'company_ids': [Command.set(company.ids)],
            'reconcile': True,
        })
        income = accounts.create({
            'name': 'NI QA ingresos previos', 'code': 'NIQAINC001',
            'account_type': 'income', 'company_ids': [Command.set(company.ids)],
        })
        partner = self.env['res.partner'].with_user(SUPERUSER_ID).create({'name': 'NI QA cliente previo'})
        partner.with_company(company).property_account_receivable_id = receivable
        journal = self.env['account.journal'].with_user(SUPERUSER_ID).create({
            'name': 'Interno Ventas', 'code': 'INTV', 'type': 'sale', 'company_id': company.id,
            'l10n_latam_use_documents': False, 'l10n_ar_afip_pos_number': 0,
        })
        move = self.env['account.move'].with_user(SUPERUSER_ID).with_company(company).create({
            'move_type': 'out_invoice', 'journal_id': journal.id, 'partner_id': partner.id,
            'invoice_date': '2026-11-01', 'date': '2026-11-01',
            'invoice_line_ids': [Command.create({
                'name': 'QA venta interna previa', 'quantity': 1, 'price_unit': 10,
                'account_id': income.id,
            })],
        })
        circuit = self.circuits.create({
            'name': company.name, 'company_id': company.id, 'user_id': self.owner.id,
        })

        with self.assertRaises(ValidationError), self.cr.savepoint():
            circuit._initialize()

        circuit.with_context(ni_confirm_adopt_legacy_journals=True)._initialize()

        self.assertEqual(journal.ni_circuit_id, circuit)
        move.invalidate_recordset(['ni_circuit_id'])
        self.assertEqual(move.ni_circuit_id, circuit)
        other_moves = self.env['account.move'].with_user(self.other).with_context(
            allowed_company_ids=company.ids)
        self.assertFalse(other_moves.search([('id', '=', move.id)]))

    def test_reports_exclude_private_for_other_user(self):
        circuit = self.circuits[0]
        report = self.env.ref('account_reports.general_ledger_report').with_user(self.other).with_context(
            allowed_company_ids=circuit.company_id.ids)
        options = report.get_options({})
        options['date'] = dict(options.get('date', {}),
                               date_from='2026-11-01', date_to='2026-11-30', mode='range')
        before = report.get_report_information(options)['lines']
        invoice = self.invoice(circuit)
        invoice.action_post()
        self.assertEqual(before, report.get_report_information(options)['lines'])
        options['forced_domain'] = [('id', 'in', invoice.line_ids.ids)]
        for elevated in (False, True):
            query = report.sudo(elevated)._get_report_query(options, None)
            found = self.env.execute_query(query.select(SQL.identifier('account_move_line', 'id')))
            self.assertFalse(set(row[0] for row in found) & set(invoice.line_ids.ids))

    def test_owner_report_and_refund(self):
        circuit = self.circuits[0]
        invoice = self.invoice(circuit)
        invoice.action_post()
        refund = invoice._reverse_moves([{'date': fields.Date.to_date('2026-11-02')}], cancel=False)
        refund.action_post()
        self.assertTrue(all(l.account_id.ni_circuit_id == circuit for l in refund.line_ids))
        report = self.env.ref('account_reports.general_ledger_report').with_user(self.owner).with_context(
            allowed_company_ids=circuit.company_id.ids)
        options = report.get_options({})
        options['date'] = dict(options.get('date', {}),
                               date_from='2026-11-01', date_to='2026-11-30', mode='range')
        query = report._get_report_query(options, None)
        found = self.env.execute_query(query.select(SQL.identifier('account_move_line', 'id')))
        self.assertTrue(set(row[0] for row in found) & set(invoice.line_ids.ids))


    def test_attachment_privacy_after_new_record(self):
        # Warm rule caches before creation to detect stale visibility domains.
        attachments = self.env['ir.attachment'].with_user(self.other)
        attachments.search_count([])
        invoice = self.invoice(self.circuits[0])
        attachment = self.env['ir.attachment'].with_user(self.owner).create({
            'name': 'QA interno.txt', 'type': 'binary', 'datas': 'UUE=',
            'res_model': 'account.move', 'res_id': invoice.id,
        })
        self.assertFalse(attachments.search([('id', '=', attachment.id)]))
        with self.assertRaises(AccessError), self.cr.savepoint():
            attachment.with_user(self.other).read(['datas'])
        with self.assertRaises(AccessError), self.cr.savepoint():
            attachment.write({'public': True})


    def test_native_accounting_remains_operational(self):
        company = self.companies[0]
        admin_accounts = self.env['account.account'].with_user(SUPERUSER_ID).with_company(company)
        income = admin_accounts.create({
            'name': 'NI QA ingreso habitual', 'code': 'QAORD002', 'account_type': 'income',
            'company_ids': [Command.set(company.ids)]})
        receivable = admin_accounts.create({
            'name': 'NI QA cliente habitual', 'code': 'QAORD003', 'account_type': 'asset_receivable',
            'company_ids': [Command.set(company.ids)], 'reconcile': True})
        journal = self.env['account.journal'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA diario habitual', 'code': 'QAORD', 'type': 'sale',
            'company_id': company.id, 'default_account_id': income.id,
            'l10n_latam_use_documents': False})
        self.partner.with_company(company).property_account_receivable_id = receivable
        plan = self.env['account.analytic.plan'].create({'name': 'NI QA plan habitual'})
        analytic = self.env['account.analytic.account'].create({
            'name': 'NI QA centro habitual', 'plan_id': plan.id, 'company_id': company.id})
        invoice = self.env['account.move'].with_user(self.other).with_context(
            allowed_company_ids=company.ids).create({
                'move_type': 'out_invoice', 'journal_id': journal.id, 'partner_id': self.partner.id,
                'invoice_date': '2026-11-01',
                'invoice_line_ids': [Command.create({
                    'name': 'QA habitual', 'account_id': income.id, 'price_unit': 100,
                    'quantity': 1, 'tax_ids': [Command.clear()],
                    'analytic_distribution': {str(analytic.id): 100},
                })],
            })
        invoice.action_post()
        self.assertFalse(invoice.ni_circuit_id)
        self.assertEqual(invoice.amount_total, 100)
        self.assertFalse(invoice.with_user(self.owner).search([('id', '=', invoice.id)]))
        with self.assertRaises((AccessError, ValidationError)), self.cr.savepoint():
            invoice.invoice_line_ids.write({'account_id': self.circuits[0]._account('income').id})


    def test_payment_method_temporary_detach(self):
        circuit = self.circuits[0]
        journal = circuit._journal('INARS')
        method = journal.inbound_payment_method_line_ids[:1]
        self.assertTrue(method)
        self.assertEqual(method.payment_account_id.ni_circuit_id, circuit)
        # Mirror account.journal's One2many recompute, which clears the inverse
        # before removing or reassigning a payment method.
        method.write({'journal_id': False})
        self.assertFalse(method.journal_id)
        method.write({'journal_id': journal.id})
        self.assertEqual(method.journal_id, journal)

    def test_payment_method_wrong_circuit_still_rejected(self):
        circuit, other = self.circuits[:2]
        method = circuit._journal('INARS').inbound_payment_method_line_ids[:1].with_user(self.owner)
        with self.assertRaises((AccessError, ValidationError)), self.cr.savepoint():
            method.write({'payment_account_id': other._account('cash_ars').id})


    def test_internal_analytic_control_compatibility(self):
        invoice = self.invoice(self.circuits[0])
        self.assertFalse(invoice.invoice_line_ids.analytic_distribution)
        self.assertTrue(invoice._ea_check_analytic_distribution())
        invoice.line_ids._validate_analytic_distribution()
        invoice.action_post()
        self.assertEqual(invoice.state, 'posted')


    def test_menu_requires_explicit_activation_even_for_administrator(self):
        manager = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'NI QA administrador', 'login': 'ni_qa_manager',
            'company_id': self.companies[0].id,
            'company_ids': [Command.set(self.companies.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                      self.env.ref('base.group_system').id])],
        })
        root = self.env.ref('nexar_it_circuito_interno.menu_setup_root')
        menus = self.env['ir.ui.menu'].with_user(manager)
        self.assertNotIn(root.id, menus._visible_menu_ids())
        manager.ni_menu_enabled = True
        self.assertIn(root.id, menus._visible_menu_ids())
        manager.ni_menu_enabled = False
        self.assertNotIn(root.id, menus._visible_menu_ids())

    def test_operator_cannot_enable_own_menu(self):
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.owner.with_user(self.owner).write({'ni_menu_enabled': True})

    def test_company_wide_analytic_default_does_not_enter_internal_circuit(self):
        circuit = self.circuits[0]
        company = circuit.company_id
        plan = self.env['account.analytic.plan'].create({'name': 'NI QA plan general'})
        analytic = self.env['account.analytic.account'].create({
            'name': 'NI QA centro general', 'plan_id': plan.id, 'company_id': company.id})
        self.env['account.analytic.distribution.model'].create({
            'company_id': company.id, 'analytic_distribution': {str(analytic.id): 100}})
        for kind in ('out_invoice', 'in_invoice'):
            for currency in (self.ars, self.usd):
                invoice = self.invoice(circuit, kind, currency)
                invoice.action_post()
                self.assertTrue(all(not line.analytic_distribution for line in invoice.line_ids))
                self.pay(invoice, circuit, currency)
        internal_lines = self.env['account.move.line'].with_user(self.owner).search([
            ('ni_circuit_id', '=', circuit.id)])
        self.assertTrue(all(not line.analytic_distribution for line in internal_lines))

    def test_management_reader_consolidated_and_no_mutation(self):
        circuit = self.circuits[0]
        company = circuit.company_id
        reader = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'NI QA gerencia', 'login': 'ni_qa_reader', 'company_id': company.id,
            'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                      self.env.ref('nexar_it_circuito_interno.group_reader').id])]})
        accounts = self.env['account.account'].with_user(SUPERUSER_ID).create([
            {'name': 'NI QA habitual A', 'code': 'QAGER001', 'account_type': 'asset_current',
             'company_ids': [Command.set(company.ids)]},
            {'name': 'NI QA habitual B', 'code': 'QAGER002', 'account_type': 'asset_current',
             'company_ids': [Command.set(company.ids)]}])
        journal = self.env['account.journal'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA habitual', 'code': 'QAGER', 'type': 'general', 'company_id': company.id})
        ordinary = self.env['account.move'].with_user(SUPERUSER_ID).with_company(company).create({
            'journal_id': journal.id, 'date': '2026-11-01',
            'line_ids': [Command.create({'name': 'QA A', 'account_id': accounts[0].id, 'debit': 10}),
                         Command.create({'name': 'QA B', 'account_id': accounts[1].id, 'credit': 10})]})
        ordinary.action_post()
        internal = self.invoice(circuit)
        internal.action_post()
        model = self.env['nexar.internal.management.report'].with_user(reader).with_context(
            allowed_company_ids=company.ids)
        totals = {}
        for scope in ('ordinary', 'internal', 'both'):
            wizard = model.create({'company_ids': [Command.set(company.ids)], 'date_from': '2026-11-01',
                                   'date_to': '2026-11-30', 'circuit_scope': scope})
            wizard.action_generate()
            rows = list(csv.reader(io.StringIO(base64.b64decode(wizard.export_file).decode('utf-8-sig')), delimiter=';'))
            totals[scope] = [float(value.replace(',', '.')) for value in rows[-1][4:]]
            with self.assertRaises(AccessError), self.cr.savepoint():
                wizard.write({'result_html': 'resultado alterado'})
        self.assertEqual(totals['both'], [a+b for a,b in zip(totals['ordinary'], totals['internal'])])
        self.assertEqual(totals['ordinary'][1:3], [10, 10])
        self.assertEqual(totals['internal'][1:3], [100, 100])
        self.assertEqual(set((ordinary | internal).with_user(reader).search([
            ('id', 'in', (ordinary | internal).ids)]).ids), set((ordinary | internal).ids))
        for record in [ordinary, internal, internal.line_ids[:1], accounts[:1], journal]:
            with self.assertRaises(AccessError), self.cr.savepoint():
                record.with_user(reader).write({})
            with self.assertRaises(AccessError), self.cr.savepoint():
                record.with_user(reader).sudo().unlink()
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env['account.move'].with_user(reader).create({'journal_id': journal.id})
        with self.assertRaises(AccessError), self.cr.savepoint():
            model.create({'company_ids': [Command.set(self.companies[1].ids)],
                          'date_from': '2026-11-01', 'date_to': '2026-11-30'}).action_generate()

    def test_duplicate_reference_uses_accessible_candidates(self):
        first = self.invoice(self.circuits[0], 'in_invoice')
        second = self.invoice(self.circuits[0], 'in_invoice')
        first.ref = second.ref = 'NI QA referencia repetida'
        company = self.circuits[0].company_id
        payable = self.env['account.account'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA proveedor habitual', 'code': 'QADUP001', 'account_type': 'liability_payable',
            'reconcile': True, 'company_ids': [Command.set(company.ids)]})
        expense = self.env['account.account'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA gasto habitual', 'code': 'QADUP002', 'account_type': 'expense',
            'company_ids': [Command.set(company.ids)]})
        self.partner.with_company(company).property_account_payable_id = payable
        journal = self.env['account.journal'].with_user(SUPERUSER_ID).create({
            'name': 'NI QA compras habituales', 'code': 'QADUP', 'type': 'purchase',
            'company_id': company.id, 'default_account_id': expense.id, 'l10n_latam_use_documents': False})
        hidden = self.env['account.move'].with_user(SUPERUSER_ID).with_company(company).create({
            'move_type': 'in_invoice', 'journal_id': journal.id, 'partner_id': self.partner.id,
            'invoice_date': first.invoice_date, 'currency_id': first.currency_id.id, 'ref': first.ref,
            'invoice_line_ids': [Command.create({'name': 'QA duplicado habitual', 'price_unit': 100,
                                               'quantity': 1, 'tax_ids': [Command.clear()]})]})
        other = self.invoice(self.circuits[1], 'in_invoice')
        other.ref = first.ref
        duplicates = first._fetch_duplicate_reference()[first]
        self.assertIn(second, duplicates)
        self.assertNotIn(other, duplicates)
        self.assertNotIn(hidden, duplicates)
        rows = (first | second).read(['duplicated_ref_ids', 'is_exact_move_duplicate'])
        self.assertEqual(len(rows), 2)
