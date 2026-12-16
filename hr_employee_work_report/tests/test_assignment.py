"""Pruebas de integración: ejecutar en Odoo 18 con las dependencias instaladas."""
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace

from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user

from ..models.work_report import current_work_date
from ..models import assignment as assignment_module, work_report as report_module
from ..controllers import main as portal_module


@tagged('post_install', '-at_install')
class TestAssignedWorkReports(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].sudo().set_param('hr_employee_work_report.assignment_bootstrap_v1', '1')
        cls.department = cls.env['hr.department'].create({'name': 'Técnico - test asignación'})
        cls.env.ref('hr_employee_work_report.portal_action_work_report').write({
            'department_ids': [(4, cls.department.id)], 'active': True,
        })
        cls.u1 = new_test_user(cls.env, login='optima_assignment_test_1', groups='base.group_user,project.group_project_user')
        cls.u2 = new_test_user(cls.env, login='optima_assignment_test_2', groups='base.group_user,project.group_project_user')
        cls.e1, cls.e2 = cls.env['hr.employee'].create([
            {'name': user.name, 'user_id': user.id, 'company_id': cls.env.company.id,
             'department_id': cls.department.id, 'allow_kiosk_access': True}
            for user in (cls.u1, cls.u2)
        ])
        partner = cls.env['res.partner'].create({'name': 'Cliente test asignación'})
        product = cls.env['product.product'].create({'name': 'Servicio test asignación', 'type': 'service'})
        cls.order = cls.env['sale.order'].create({'partner_id': partner.id, 'state': 'sale', 'order_line': [
            (0, 0, {'product_id': product.id, 'product_uom_qty': 1, 'price_unit': 100}),
        ]})
        cls.project = cls.env['project.project'].create({'name': 'Proyecto test asignación', 'allow_timesheets': True})
        cls.reports = cls.env['employee.work.report']
        cls.plans = cls.env['employee.work.report.assignment']

    def setUp(self):
        super().setUp()
        # La hora configurada no condiciona las pruebas de asignación.
        self.close_patch = patch.object(assignment_module, 'configured_close_time', return_value='00:00')
        self.report_close_patch = patch.object(report_module, 'configured_close_time', return_value='00:00')
        self.close_patch.start()
        self.report_close_patch.start()
        self.addCleanup(self.close_patch.stop)
        self.addCleanup(self.report_close_patch.stop)

    def _task(self, name, users):
        return self.env['project.task'].create({'name': name, 'project_id': self.project.id,
            'sale_line_id': self.order.order_line.id, 'user_ids': [(6, 0, users.ids)]})

    def _report(self, task, day=None):
        return self.reports.search([('task_id', '=', task.id), ('work_date', '=', day or current_work_date())])

    def _wizard(self, task, users, accept=False):
        return self.env['employee.work.report.assignment.confirm'].create({
            'task_id': task.id, 'user_ids': [(6, 0, users.ids)], 'accept_loss': accept,
            'original_users': ','.join(map(str, sorted(task.user_ids.ids))),
        })

    def test_create_collective_and_no_duplicates(self):
        task = self._task('Colectivo', self.u1 | self.u2)
        report = self._report(task)
        self.assertEqual(len(report), 1)
        self.assertEqual(report.participant_ids, self.e1 | self.e2)
        self.assertEqual(report.report_type, 'collective')
        self.assertFalse(report.work1_start)
        self.plans._cron_activate_scheduled_reports()
        self.assertEqual(self._report(task), report)

    def test_registered_fleet_vehicle_selection_and_snapshot(self):
        report = self._report(self._task('Vehículo de flota', self.u1 | self.u2))
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Marca prueba partes'})
        model = self.env['fleet.vehicle.model'].create({'name': 'Modelo prueba', 'brand_id': brand.id})
        registered = self.env.ref('fleet.fleet_vehicle_state_registered')
        pending = self.env.ref('fleet.fleet_vehicle_state_to_order')
        other_company = self.env['res.company'].create({'name': 'Otra compañía prueba flota'})
        vehicle, unregistered, archived, foreign, shared = self.env['fleet.vehicle'].create([
            {'model_id': model.id, 'license_plate': plate, 'state_id': state.id,
             'active': active, 'company_id': company.id if company else False}
            for plate, state, active, company in (
                ('TEST1', registered, True, self.env.company),
                ('TEST2', pending, True, self.env.company),
                ('TEST3', registered, False, self.env.company),
                ('TEST4', registered, True, other_company),
                ('TEST5', registered, True, False),
            )
        ])
        options = {o['id'] for o in report._portal_vehicle_options()}
        self.assertIn(str(vehicle.id), options)
        self.assertIn(str(shared.id), options)
        for invalid in (unregistered, archived, foreign):
            self.assertNotIn(str(invalid.id), options)
            with self.assertRaises(ValidationError):
                report.write({'vehicle_id': invalid.id})
        revision = report.revision
        report.write({'vehicle_id': vehicle.id})
        self.assertEqual(report.vehicle_id, vehicle)
        self.assertIn('TEST1', report.vehicle_name)
        self.assertTrue(report.has_user_changes)
        self.assertGreater(report.revision, revision)
        snapshot = report.vehicle_name
        vehicle.write({'license_plate': 'CHANGED', 'active': False})
        self.assertEqual(report.vehicle_name, snapshot)
        self.assertTrue(next(o for o in report._portal_vehicle_options() if o['id'] == str(vehicle.id))['historical'])
        report._reset_content()
        self.assertFalse(report.vehicle_id or report.vehicle_name)
        report.write({'vehicle_name': 'Furgoneta histórica'})
        self.assertEqual(report._portal_vehicle_value(), 'legacy')
        self.assertEqual(report._portal_vehicle_options()[0]['id'], 'legacy')
        report.write({'vehicle_id': shared.id})
        self.assertEqual(report.vehicle_id, shared)
        self.assertIn('TEST5', report.vehicle_name)
        report.write({'vehicle_id': False})
        self.assertFalse(report.vehicle_id or report.vehicle_name)
        # Controlador real con la autenticación y el bloqueo ya resueltos.
        controller = portal_module.EmployeeWorkReportPortal()
        with patch.object(controller, '_employee_or_error', return_value=(self.e1, None)), \
                patch.object(controller, '_editable_report', return_value=(report.sudo(), None)), \
                patch.object(portal_module, 'request', SimpleNamespace(env=self.env)):
            def choose(value, expected=''):
                return controller.update_details(report_id=report.id,
                    details={'vehicle_id': value}, expected={'vehicle_id': expected},
                    reset_version=report.reset_version)
            self.assertFalse(choose('vehículo inventado')['ok'])
            self.assertFalse(choose(str(foreign.id))['ok'])
            self.assertFalse(choose(str(unregistered.id))['ok'])
            self.assertFalse(choose(str(archived.id))['ok'])
            self.assertFalse(choose('9999999999')['ok'])
            result = choose(str(shared.id))
            self.assertTrue(result['ok'])
            self.assertEqual(result['report']['form']['vehicle_id'], str(shared.id))
            self.assertEqual(result['report']['vehicle_name'], report.vehicle_name)
            self.assertEqual(choose('', expected='')['code'], 'conflict')
            self.assertTrue(choose(str(shared.id), expected='')['ok'])
            self.assertTrue(choose('', expected=str(shared.id))['ok'])
            self.assertFalse(report.vehicle_id or report.vehicle_name)

    def test_move_next_day_and_daily_continuity(self):
        task = self._task('Hoy', self.u1)
        original = self._report(task)
        next_task = self._task('Mañana', self.u1)
        self.assertFalse(self._report(next_task))
        self.assertEqual(self._report(task), original)
        tomorrow = current_work_date() + timedelta(days=1)
        for day in (tomorrow, tomorrow + timedelta(days=1)):
            with patch.object(assignment_module, 'current_work_date', return_value=day), \
                    patch.object(report_module, 'current_work_date', return_value=day):
                self.plans._cron_activate_scheduled_reports()
                self.assertEqual(len(self._report(next_task, day)), 1)
                self.assertFalse(self._report(task, day))

    def test_edited_unassign_requires_explicit_confirmation(self):
        task = self._task('Individual editado', self.u1)
        report = self._report(task)
        report.write({'observations': 'Trabajo realizado'})
        with self.assertRaises(RedirectWarning):
            task.write({'user_ids': [(5, 0, 0)]})
        self.assertEqual(task.user_ids, self.u1)
        self.assertEqual(report.observations, 'Trabajo realizado')
        wizard = self._wizard(task, self.env['res.users'])
        with self.assertRaises(UserError):
            wizard.action_confirm()
        wizard.accept_loss = True
        wizard.action_confirm()
        self.assertFalse(report.exists())
        self.assertFalse(task.user_ids)

    def test_collective_removal_preserves_shared_content(self):
        task = self._task('Colectivo editado', self.u1 | self.u2)
        report = self._report(task)
        report.write({'observations': 'Información compartida'})
        self._wizard(task, self.u2, True).action_confirm()
        self.assertEqual(report.participant_ids, self.e2)
        self.assertEqual(report.employee_id, self.e2)
        self.assertEqual(report.report_type, 'individual')
        self.assertEqual(report.observations, 'Información compartida')

    def test_reset_preserves_assignment_and_invalidates_old_revision(self):
        task = self._task('Reset colectivo', self.u1 | self.u2)
        report = self._report(task)
        report.write({'vehicle_name': 'Furgoneta', 'observations': 'Trabajo', 'work1_start': '08:00'})
        self.env['employee.work.report.material'].create({'report_id': report.id, 'code': 'SKU-TEST', 'quantity': 1})
        version = report.reset_version
        report._reset_content()
        self.assertEqual(report.reset_version, version + 1)
        self.assertEqual(report.participant_ids, self.e1 | self.e2)
        self.assertEqual(report.task_id, task)
        self.assertFalse(report.vehicle_name or report.observations or report.material_ids or report.work1_start)

    def test_empty_unassign_and_partial_hours(self):
        task = self._task('Vacío', self.u1)
        report = self._report(task)
        task.write({'user_ids': [(5, 0, 0)]})
        self.assertFalse(report.exists())
        task.write({'user_ids': [(4, self.u1.id)]})
        report = self._report(task)
        report.write({'work1_start': '08:00'})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            report.write({'work1_end': '07:00'})
        report.write({'work1_end': '10:00'})
        self.assertEqual(report._hours_from_intervals(), 2.0)

    def test_shared_questionnaire_completion_and_reset(self):
        task = self._task('Cuestionario compartido', self.u1 | self.u2)
        report = self._report(task)
        self.assertFalse(report.questionnaire_completed)
        with self.assertRaises(ValidationError):
            report._complete_questionnaire()
        report.write({'work1_start': '08:00', 'work1_end': '12:00'})
        self.assertFalse(report.questionnaire_completed)
        revision = report.revision
        report._complete_questionnaire()
        self.assertTrue(report.questionnaire_completed)
        self.assertEqual(report.revision, revision + 1)
        self.assertEqual(report.state, 'draft')
        self.assertEqual(report.participant_ids, self.e1 | self.e2)
        report._complete_questionnaire()
        self.assertEqual(report.revision, revision + 1)
        report._reset_content()
        self.assertFalse(report.questionnaire_completed)
        self.assertEqual(report.participant_ids, self.e1 | self.e2)

    def test_travel_hours_collective(self):
        task = self._task('Viajes', self.u1 | self.u2)
        report = self._report(task)
        report.write({'work1_start': '08:30', 'work1_end': '14:00',
                      'travel1_enabled': True, 'travel1_depart': '07:45'})
        with self.assertRaises(ValidationError):
            report._hours_from_intervals()
        report.write({'travel1_arrive': '08:30'})
        self.assertAlmostEqual(report._hours_from_intervals(), 6.25)
        report.write({'travel1_arrive': '09:00'})
        self.assertAlmostEqual(report._hours_from_intervals(), 6.25)
        report.write({'travel2_enabled': True, 'travel2_depart': '14:00', 'travel2_arrive': '14:45'})
        self.assertAlmostEqual(report._hours_from_intervals(), 7.0)
        report.write({'work2_enabled': True, 'work2_start': '15:00', 'work2_end': '18:00'})
        self.assertAlmostEqual(report._hours_from_intervals(), 10.0)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            report.write({'travel2_arrive': '13:00'})
        report._ensure_timesheets()
        report._ensure_timesheets()
        lines = self.env['account.analytic.line'].search([('work_report_id', '=', report.id)])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines.mapped('unit_amount'), [10.0, 10.0])
