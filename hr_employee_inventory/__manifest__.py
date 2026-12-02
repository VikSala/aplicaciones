{
    "name": "ÓPTIMA - Inventario desde el portal del empleado",
    "summary": "Incorporaciones de existencias desde el móvil con SKU, ubicaciones por producto y permisos de tarjetas",
    "version": "18.0.1.0.1",
    "category": "Inventory/Inventory",
    "license": "LGPL-3",
    "depends": ["hr_attendance_employee_portal", "stock", "base_setup"],
    "data": [
        "security/ir.model.access.csv",
        "data/portal_action.xml",
        "data/sequence.xml",
        "views/product_views.xml",
        "views/res_config_settings_views.xml",
        "views/inventory_operation_views.xml",
    ],
    "assets": {
        "hr_attendance.assets_public_attendance": [
            "hr_employee_inventory/static/src/js/inventory_kiosk.js",
            "hr_employee_inventory/static/src/xml/inventory_kiosk.xml",
            "hr_employee_inventory/static/src/scss/inventory_kiosk.scss",
        ],
    },
    "installable": True,
    "application": False,
}
