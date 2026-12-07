import base64
import csv
import io
from collections import defaultdict
from html import escape

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from .visibility import READER_GROUP


class ManagementReport(models.TransientModel):
    _name = 'nexar.internal.management.report'
    _description = 'Informe gerencial de ambos circuitos'

    company_ids = fields.Many2many('res.company', string='Empresas', required=True,
                                 default=lambda self: self.env.companies)
    date_from = fields.Date(string='Desde', required=True,
                           default=lambda self: fields.Date.today().replace(day=1))
    date_to = fields.Date(string='Hasta', required=True, default=fields.Date.today)
    circuit_scope = fields.Selection([
        ('both', 'Ambos circuitos consolidados'),
        ('ordinary', 'Solo circuito habitual'),
        ('internal', 'Solo circuito interno'),
    ], string='Circuitos incluidos', required=True, default='both')
    journal_ids = fields.Many2many('account.journal', string='Diarios opcionales')
    account_ids = fields.Many2many('account.account', string='Cuentas opcionales')
    result_html = fields.Html(string='Balance de comprobación', readonly=True, sanitize=True)
    export_file = fields.Binary(string='Archivo CSV', readonly=True, attachment=False)
    export_filename = fields.Char(string='Nombre de archivo', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        self._require_reader()
        if any({'result_html', 'export_file', 'export_filename'} & vals.keys() for vals in vals_list):
            raise AccessError(_('Los resultados se generan desde el informe.'))
        return super().create(vals_list)

    def write(self, vals):
        self._require_reader()
        if {'result_html', 'export_file', 'export_filename'} & vals.keys():
            raise AccessError(_('Los resultados se generan desde el informe.'))
        return super().write(dict(vals, result_html=False, export_file=False, export_filename=False))

    def _require_reader(self):
        if not self.env.user.has_group(READER_GROUP):
            raise AccessError(_('Se requiere el permiso de consulta gerencial.'))

    def _report_domain(self):
        self.ensure_one()
        self._require_reader()
        self.check_access('read')
        if not self.company_ids or self.company_ids - self.env.user.company_ids:
            raise AccessError(_('Seleccioná únicamente empresas habilitadas para tu usuario.'))
        if self.date_from > self.date_to:
            raise ValidationError(_('La fecha Desde no puede ser posterior a Hasta.'))
        if len(self.company_ids.currency_id) != 1:
            raise ValidationError(_('Este informe requiere empresas con la misma moneda principal.'))
        if any(j.company_id not in self.company_ids for j in self.journal_ids):
            raise ValidationError(_('Los diarios deben pertenecer a las empresas seleccionadas.'))
        if any(not (a.company_ids & self.company_ids) for a in self.account_ids):
            raise ValidationError(_('Las cuentas deben pertenecer a las empresas seleccionadas.'))
        domain = [('company_id', 'in', self.company_ids.ids), ('parent_state', '=', 'posted')]
        if self.circuit_scope != 'both':
            domain.append(('move_id.journal_id.ni_circuit_id',
                           '!=' if self.circuit_scope == 'internal' else '=', False))
        if self.journal_ids:
            domain.append(('journal_id', 'in', self.journal_ids.ids))
        if self.account_ids:
            domain.append(('account_id', 'in', self.account_ids.ids))
        return domain

    @staticmethod
    def _csv_text(value):
        value = str(value)
        return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value

    def action_generate(self):
        self.ensure_one()
        domain = self._report_domain()
        lines = self.env['account.move.line'].with_context(allowed_company_ids=self.company_ids.ids)
        opening = lines._read_group(domain + [('date', '<', self.date_from)],
                                    ['company_id', 'account_id', 'journal_id'], ['balance:sum'])
        period = lines._read_group(domain + [('date', '>=', self.date_from), ('date', '<=', self.date_to)],
                                   ['company_id', 'account_id', 'journal_id'], ['debit:sum', 'credit:sum'])
        values = defaultdict(lambda: [0.0, 0.0, 0.0])
        records = {}
        for company, account, journal, balance in opening:
            key = (company.id, account.id, journal.id)
            records[key] = (company, account, journal)
            values[key][0] = balance
        for company, account, journal, debit, credit in period:
            key = (company.id, account.id, journal.id)
            records[key] = (company, account, journal)
            values[key][1:] = [debit, credit]
        rows = []
        totals = [0.0] * 4
        for key in sorted(values):
            company, account, journal = records[key]
            initial, debit, credit = values[key]
            closing = initial + debit - credit
            label = 'CDP' if journal.ni_circuit_id else 'Fiscal'
            rows.append([company.name, label, journal.display_name, account.with_company(company).code, account.name,
                         initial, debit, credit, closing])
            for i, amount in enumerate([initial, debit, credit, closing]):
                totals[i] += amount
        rows.sort(key=lambda row: (row[0], row[3], row[1], row[2]))
        currency = self.company_ids.currency_id.name
        labels = dict(self._fields['circuit_scope']._description_selection(self.env))
        title = '%s | %s a %s | %s' % (labels[self.circuit_scope], self.date_from, self.date_to, currency)
        headings = ['Empresa', 'Circuito', 'Diario', 'Código', 'Cuenta', 'Saldo inicial', 'Debe', 'Haber', 'Saldo final']
        def amount_text(amount):
            return f'{amount:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
        html = ['<h3>%s</h3>' % escape(title),
                '<p>Solo asientos registrados. Saldos en moneda principal. Sin eliminaciones entre empresas. '
                'No sumar nuevamente operaciones duplicadas entre circuitos.</p>',
                '<div class="table-responsive"><table class="table table-sm table-bordered"><thead><tr>']
        html += ['<th>%s</th>' % escape(h) for h in headings]
        html.append('</tr></thead><tbody>')
        for row in rows:
            html.append('<tr>' + ''.join('<td>%s</td>' % escape(str(v)) for v in row[:5]) +
                        ''.join('<td class="text-end">%s</td>' % amount_text(v) for v in row[5:]) + '</tr>')
        html.append('<tr><th colspan="5">Total</th>' + ''.join(
            '<th class="text-end">%s</th>' % amount_text(v) for v in totals) + '</tr></tbody></table></div>')
        if not rows:
            html.append('<p>No hay movimientos registrados para los filtros seleccionados.</p>')
        output = io.StringIO(newline='')
        writer = csv.writer(output, delimiter=';')
        writer.writerow(['Informe gerencial', title])
        writer.writerow(headings)
        for row in rows:
            writer.writerow([self._csv_text(v) for v in row[:5]] + [f'{v:.2f}'.replace('.', ',') for v in row[5:]])
        writer.writerow(['Total', '', '', '', ''] + [f'{v:.2f}'.replace('.', ',') for v in totals])
        super(ManagementReport, self).write({
            'result_html': ''.join(html),
            'export_file': base64.b64encode(output.getvalue().encode('utf-8-sig')),
            'export_filename': 'Informe-gerencial-%s-%s.csv' % (self.circuit_scope, self.date_to),
        })
        return {'type': 'ir.actions.act_window', 'name': _('Informe gerencial'),
                'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'current'}

    def action_open_entries(self):
        domain = self._report_domain() + [('date', '>=', self.date_from), ('date', '<=', self.date_to)]
        return {'type': 'ir.actions.act_window', 'name': _('Apuntes del informe gerencial'),
                'res_model': 'account.move.line', 'view_mode': 'list,pivot,graph', 'domain': domain,
                'context': {'allowed_company_ids': self.company_ids.ids, 'create': False, 'edit': False,
                            'delete': False, 'search_default_posted': 1}}
