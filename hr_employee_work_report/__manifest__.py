{
    "name": "Partes de trabajo - Portal del empleado (fase 6, ajuste PDF)",
    "summary": "Cierre diario, PDF corporativo y partes de horas por operario",
    "version": "18.0.1.4.1",
    "category": "Project",
    "license": "LGPL-3",
    "depends": ["hr_attendance_employee_portal", "sale_project", "hr_timesheet"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_sequence.xml",
        "data/ir_cron.xml",
        "views/work_report_views.xml",
        "views/project_task_views.xml",
        "reports/work_report_template.xml",
    ],
    "assets": {
        "hr_attendance.assets_public_attendance": [
            "hr_employee_work_report/static/src/js/work_report_kiosk.js",
            "hr_employee_work_report/static/src/xml/work_report_kiosk.xml",
            "hr_employee_work_report/static/src/scss/work_report_kiosk.scss",
        ],
    },
    "installable": True,
    "application": False,
}
