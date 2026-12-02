{
    "name": "Portal personal del empleado - Quiosco",
    "summary": "Menu movil de acciones y autenticacion PIN sin registrar asistencias",
    "version": "18.0.1.0.8",
    "category": "Human Resources/Attendances",
    "license": "LGPL-3",
    "depends": ["hr_attendance_employee_allow_kiosk_custom"],
    "data": [
        "security/ir.model.access.csv",
        "views/hr_department_views.xml",
    ],
    "assets": {
        "hr_attendance.assets_public_attendance": [
            "hr_attendance_employee_portal/static/src/js/portal_kiosk.js",
            "hr_attendance_employee_portal/static/src/xml/portal_kiosk.xml",
            "hr_attendance_employee_portal/static/src/scss/portal_kiosk.scss",
        ],
    },
    "installable": True,
    "application": False,
}
