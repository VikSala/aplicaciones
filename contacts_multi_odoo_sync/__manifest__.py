{
    'name': 'Contactos • Actualizar Odoos',
    'version': '18.0.1.0.11',
    'summary': 'Distribución unidireccional de contactos a varias bases Odoo 18',
    'category': 'Sales/CRM',
    'license': 'LGPL-3',
    'depends': ['contacts', 'mail'],
    'data': [
        'security/ir.model.access.csv', 'security/rules.xml',
        'views/settings.xml', 'views/history.xml', 'views/partner.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
}
