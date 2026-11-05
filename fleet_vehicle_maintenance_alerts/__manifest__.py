{
    "name": "Flota - Alertas de ITV y cambio de aceite",
    "summary": "Alertas internas por usuario para ITV y cambio de aceite",
    "version": "18.0.1.0.0",
    "category": "Human Resources/Fleet",
    "author": "Personalización",
    "website": "",
    "license": "LGPL-3",
    "depends": ["fleet", "web"],
    "data": [
        "security/ir.model.access.csv",
        "security/alert_preference_rules.xml",
        "views/fleet_vehicle_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "fleet_vehicle_maintenance_alerts/static/src/js/fleet_alert_service.js",
        ],
    },
    "application": False,
    "installable": True,
    "auto_install": False,
}
