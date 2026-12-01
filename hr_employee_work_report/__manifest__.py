{
    "name": "Partes de trabajo - Portal del empleado (mejoras de móvil y PDF)",
    "summary": "Partes móviles con adjuntos multimedia S3 y cierre configurable",
    "version": "18.0.1.5.1",
    "category": "Project",
    "license": "LGPL-3",
    "depends": ["hr_attendance_employee_portal", "sale_project", "hr_timesheet", "aglow_s3_attachment_storage"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_sequence.xml",
        "data/ir_cron.xml",
        "data/ir_cron_media.xml",
        "views/res_config_settings_views.xml",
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
