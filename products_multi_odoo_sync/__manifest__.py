{
    'name': 'Productos • Actualizar Odoos',
    'version': '18.0.1.0.17',
    'summary': 'Distribución unidireccional de productos a varias bases Odoo 18',
    'category': 'Inventory/Inventory',
    'license': 'LGPL-3',
    'depends': [
        'product', 'mail', 'stock', 'sale', 'product_brand',
        'website_sale', 'website_sale_stock',
    ],
    'data': [
        'security/ir.model.access.csv', 'security/rules.xml',
        'views/settings.xml', 'views/history.xml', 'views/product.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
}
