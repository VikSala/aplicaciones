# Portal personal del empleado – Odoo 18 Community

Versión **18.0.1.0.8**. Actualización sobre el módulo de portal existente.

## Tarjetas por departamento

- **Fichar**: siempre disponible desde cualquier URL personal válida, aunque el empleado no tenga departamento.
- **Acciones adicionales**: se registran en el modelo `hr.employee.portal.action` y se autorizan según la pertenencia exacta del empleado a un departamento (`hr.employee.department_id`).
- **Administración**: en **Empleados → Departamentos → [departamento] → Portal del empleado**, las personas del grupo Responsable de RR. HH. pueden seleccionar las tarjetas autorizadas.
- Un departamento sin tarjetas asignadas solo presenta **Fichar**.
- El acceso se comprueba de nuevo en el servidor tras el PIN y en las operaciones de cada módulo; ocultar una tarjeta no es una medida de seguridad por sí sola.

La acción `work_report` la registra `hr_employee_work_report`. Una futura acción `inventory` se podrá registrar desde su propio módulo y ampliar el método OWL `portalLaunchAction` para abrirla.

**Actualización**: no hay que regenerar las URLs. Primero actualizar este módulo y después `hr_employee_work_report`.

## PIN de sesión compartida (v18.0.1.0.8)

- El empleado introduce el PIN del portal una vez y puede cambiar entre todas sus tarjetas autorizadas sin volver a introducirlo.
- La sesión vence tras **30 minutos de inactividad**; cada operación autorizada renueva el plazo.
- Las tarjetas siguen sujetas a permisos de departamento comprobados desde el servidor en cada petición.
- Regenerar la URL personal, revocar el acceso al quiosco o cerrar sesión invalida el acceso anterior.
- El botón «Cerrar sesión» permite terminar la sesión manualmente desde el menú.
- **Fichar** conserva el proceso original de asistencia y la validación que Odoo solicite al registrar una entrada o salida.
- No se almacenan PIN en el navegador; se utiliza la sesión de Odoo.
