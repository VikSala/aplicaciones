{
    'name': 'Inventario • Actualizar Información Comercial',
    'version': '18.0.1.0.1',
    'category': 'Inventory/Inventory',
    'summary': 'Stock comercial, prefijos y disponibilidad web desde Excel y varios Odoos',
    'license': 'LGPL-3',
    'depends': ['stock', 'product_brand', 'website_sale_stock'],
    'external_dependencies': {'python': ['openpyxl']},
    'data': ['security/ir.model.access.csv', 'security/rules.xml', 'data/cron.xml', 'views/config.xml'],
    'installable': True,
    'application': False,
}
