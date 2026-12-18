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

    def _task(self, name, users, day='today'):
        return self.env['project.task'].create({'name': name, 'project_id': self.project.id,
            'work_report_date': current_work_date() if day == 'today' else day,
            'sale_line_id': self.order.order_line.id, 'user_ids': [(6, 0, users.ids)]})

    def _report(self, task, day=None):
        return self.reports.search([('task_id', '=', task.id), ('work_date', '=', day or current_work_date())])

    def _wizard(self, task, users, accept=False):
        return self.env['employee.work.report.assignment.confirm'].create({
            'task_id': task.id, 'original_date': task.work_report_date, 'work_report_date': task.work_report_date,
            'user_ids': [(6, 0, users.ids)], 'accept_loss': accept,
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

    def test_explicit_dates_without_recurrence(self):
        day = current_work_date() + timedelta(days=1)
        task = self._task('Sin fecha', self.u1, False)
        self.assertFalse(self._report(task))
        task.work_report_date = day
        self.assertFalse(self._report(task))
        for when in (day, day + timedelta(days=1)):
            with patch.object(assignment_module, 'current_work_date', return_value=when), \
                    patch.object(report_module, 'current_work_date', return_value=when):
                self.plans._cron_activate_scheduled_reports()
                self.assertEqual(len(self._report(task, when)), int(when == day))

    def test_multiple_visits_and_personal_summary(self):
        today = current_work_date()
        first = self._report(self._task('Colectivo', self.u1 | self.u2))
        other = self.order.copy()
        other.write({'state': 'sale'})
        second = self._report(self.env['project.task'].create({
            'name': 'Segundo PV', 'project_id': self.project.id, 'work_report_date': today,
            'sale_line_id': other.order_line.id, 'user_ids': [(6, 0, self.u1.ids)]}))
        self.assertTrue(first and second)
        self.assertNotEqual(first.order_id, second.order_id)
        daily = self.env['employee.work.report.daily']
        first.write({'work1_start': '08:30', 'work1_end': '11:00', 'travel1_enabled': True,
                     'travel1_depart': '07:45', 'travel1_arrive': '08:30'})
        first._complete_questionnaire()
        self.assertFalse(daily._find(self.e1, today))
        alone = daily._find(self.e2, today)
        self.assertTrue(alone.ready)
        self.assertEqual(alone.summary['coworkers'], self.e1.name)
        second.write({'work1_start': '11:30', 'work1_end': '15:00'})
        second._complete_questionnaire()
        both = daily._find(self.e1, today)
        self.assertEqual([r['start'] for r in both.summary['rows']], ['07:45', '11:30'])
        self.assertEqual(both.summary['coworkers'], self.e2.name)
        both._save_breaks(dict(break_start='11:00', break_end='11:30', lunch_start='', lunch_end=''))
        self.assertFalse(alone.break_start)
        with self.assertRaises(ValidationError):
            both._save_breaks(dict(break_start='11:20', break_end='11:00', lunch_start='', lunch_end=''))
        second._reset_content()
        self.assertFalse(both.ready)
        self.assertTrue(alone.ready)
        self._wizard(second.task_id, self.env['res.users'], True).action_confirm()
        self.assertTrue(both.ready)
        self.assertEqual(len(both.summary['rows']), 1)
        self.assertEqual(both.break_start, '11:00')
        self._task('Visita adicional', self.u1)
        self.assertFalse(both.ready)

    def test_reschedule_protects_edited_visit(self):
        task = self._task('Cambio de fecha', self.u1)
        visit = self._report(task)
        visit.observations = 'Conservar si se cancela'
        tomorrow = current_work_date() + timedelta(days=1)
        with self.assertRaises(RedirectWarning):
            task.write({'work_report_date': tomorrow})
        self.assertTrue(visit.exists())
        wizard = self._wizard(task, self.u1, True)
        wizard.work_report_date = tomorrow
        wizard.action_confirm()
        self.assertFalse(visit.exists())
        self.assertEqual(task.work_report_date, tomorrow)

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

    def test_discuss_collective_once_with_last_editor_and_two_diaries(self):
        import base64
        visit = self._report(self._task('Canal', self.u1 | self.u2))
        controller = portal_module.EmployeeWorkReportPortal()
        with patch.object(portal_module, 'request', SimpleNamespace(env=self.env)):
            def edit(emp, details):
                expected = portal_module._report_data(visit, include_images=False)['form']
                with patch.object(controller, '_employee_or_error', return_value=(emp, None)):
                    outcome = controller.update_details(report_id=visit.id, details=details,
                                                        expected=expected, reset_version=visit.reset_version)
                    self.assertTrue(outcome['ok'], outcome)
            edit(self.e1, {'work1_start': '08:00', 'work1_end': '11:00'})
            edit(self.e2, {'observations': 'Trabajo compartido'})
            edit(self.e1, {'observations': 'Trabajo compartido'})
        self.assertEqual(visit.last_editor_id, self.e2)
        visit._complete_questionnaire()
        days = self.env['employee.work.report.daily'].sudo()
        first, second = [days._find(emp, current_work_date()) for emp in (self.e1, self.e2)]
        pauses = dict(break_start='', break_end='', lunch_start='', lunch_end='')
        with self.assertRaises(ValidationError):
            first._finish_for_portal(self.e2, first.version, pauses)
        with self.assertRaises(ValidationError):
            first._finish_for_portal(self.e1, first.version, dict(pauses, break_end='12:00'))
        self.assertEqual(first.delivery_state, 'draft')
        version = first.version
        with patch.object(type(visit), '_pdf_bytes', return_value=b'%PDF-original') as pdf, \
                patch.object(type(first), '_pdf_bytes', return_value=b'%PDF-daily'):
            first._finish_for_portal(self.e1, version, pauses)
            first._finish_for_portal(self.e1, version, pauses)
            self.assertEqual(first.delivery_state, 'pending')
            # Una edición posterior no altera la copia del primero.
            visit.sudo()._touch_content(self.e1)
            second._finish_for_portal(self.e2, second.version, pauses)
            self.assertEqual(pdf.call_count, 1)
        shared = first.dispatch_ids & second.dispatch_ids
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared.author_id, self.e2)
        self.assertEqual(shared.user_id, self.u2)
        self.assertEqual(base64.b64decode(shared.snapshot), b'%PDF-original')
        self.assertEqual((first.dispatch_ids - shared).author_id, self.e1)
        self.assertEqual((second.dispatch_ids - shared).author_id, self.e2)
        shared.write({'state': 'error', 'error': 'Temporal'})
        self.assertEqual(first.delivery_state, 'error')
        self.assertEqual(second.delivery_state, 'error')
        (first.dispatch_ids | second.dispatch_ids).write({'state': 'sent', 'error': False})
        self.assertEqual(first.delivery_state, 'sent')
        self.assertEqual(second.delivery_state, 'sent')

    def test_discuss_rollback_and_new_assignment(self):
        visit = self._report(self._task('Publicación', self.u1))
        visit.write({'work1_start': '09:00', 'work1_end': '10:00'})
        visit._complete_questionnaire()
        daily = self.env['employee.work.report.daily'].sudo()._find(self.e1, current_work_date())
        pauses = dict(break_start='', break_end='', lunch_start='', lunch_end='')
        with patch.object(type(visit), '_pdf_bytes', return_value=b'%PDF-visit'), \
                patch.object(type(daily), '_pdf_bytes', side_effect=UserError('Fallo de prueba')):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                daily._finish_for_portal(self.e1, daily.version, pauses)
        self.assertFalse(visit.channel_prepared_at)
        self.assertEqual(daily.delivery_state, 'draft')
        with patch.object(type(visit), '_pdf_bytes', return_value=b'%PDF-visit'), \
                patch.object(type(daily), '_pdf_bytes', return_value=b'%PDF-daily'):
            daily._finish_for_portal(self.e1, daily.version, pauses)
        jobs = daily.dispatch_ids
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs.author_id, self.e1)
        self._task('Adicional', self.u1)
        self.assertFalse(daily.ready)
        self.assertEqual(daily.delivery_state, 'draft')
        self.assertEqual(len(jobs.exists()), 2)
