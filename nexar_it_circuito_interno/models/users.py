from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, ValidationError


class Users(models.Model):
    _inherit = 'res.users'

    ni_menu_enabled = fields.Boolean(
        string='Mostrar Circuito interno',
        compute='_compute_ni_menu_enabled', inverse='_inverse_ni_menu_enabled',
        groups='base.group_system',
        help='Habilita el men\u00fa para este usuario. Los permisos operativos y de configuraci\u00f3n se verifican por separado.',
    )

    @api.depends('group_ids')
    def _compute_ni_menu_enabled(self):
        group = self.env.ref('nexar_it_circuito_interno.group_menu')
        for user in self:
            user.ni_menu_enabled = group in user.group_ids

    def _inverse_ni_menu_enabled(self):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Se requieren permisos de Ajustes para habilitar el men\u00fa.'))
        group = self.env.ref('nexar_it_circuito_interno.group_menu')
        for user in self:
            command = Command.link(group.id) if user.ni_menu_enabled else Command.unlink(group.id)
            user.write({'group_ids': [command]})

    ni_reader_enabled = fields.Boolean(
        string='Consulta gerencial de ambos circuitos',
        compute='_compute_ni_reader_enabled', inverse='_inverse_ni_reader_enabled',
        groups='base.group_system',
        help='Permite consultar ambos circuitos y generar informes sin modificar datos contables.',
    )

    @api.depends('group_ids')
    def _compute_ni_reader_enabled(self):
        group = self.env.ref('nexar_it_circuito_interno.group_reader')
        for user in self:
            user.ni_reader_enabled = group in user.group_ids

    def _inverse_ni_reader_enabled(self):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Se requieren permisos de Ajustes para habilitar la consulta gerencial.'))
        group = self.env.ref('nexar_it_circuito_interno.group_reader')
        for user in self:
            command = Command.link(group.id) if user.ni_reader_enabled else Command.unlink(group.id)
            user.write({'group_ids': [command]})

    @api.constrains('group_ids')
    def _check_ni_reader_profile(self):
        reader = self.env.ref('nexar_it_circuito_interno.group_reader', raise_if_not_found=False)
        operator = self.env.ref('nexar_it_circuito_interno.group_operator', raise_if_not_found=False)
        administrator = self.env.ref('base.group_system')
        for user in self:
            if reader and reader in user.group_ids and (operator in user.group_ids or administrator in user.group_ids):
                raise ValidationError(_('La consulta gerencial requiere un usuario separado del operador y del administrador.'))
