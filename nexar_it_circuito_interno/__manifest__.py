{
    'name': 'Nexar Circuito Interno',
    'version': '19.0.2.0.9',
    'summary': 'Circuito contable privado con cajas ARS y USD',
    'author': 'Nexar IT',
    'license': 'LGPL-3',
    'depends': ['account', 'account_reports', 'l10n_ar', 'vippinn_ea_analytic_control',
                'vippinn_ea_payment_approval', 'vippinn_ea_payment_review', 'account_payment_pro',
                'account_payment_pro_receiptbook'],
    'data': ['security/groups.xml', 'security/ir.model.access.csv',
             'security/rules.xml', 'views/circuit_views.xml', 'views/user_views.xml', 'views/management_views.xml'],
    'application': True,
    'installable': True,
}
