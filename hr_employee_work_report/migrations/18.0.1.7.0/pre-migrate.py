def migrate(cr, version):
    cr.execute("ALTER TABLE employee_work_report_assignment DROP CONSTRAINT IF EXISTS employee_work_report_assignment_employee_unique")
