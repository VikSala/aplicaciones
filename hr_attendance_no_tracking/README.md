# HR Attendance No Tracking (Odoo 18)

Para bases de datos de pruebas con datos ficticios. En producción, conservar una auditoría alternativa antes de desactivar el seguimiento.

Descomprimir en una ruta de addons, reiniciar Odoo, actualizar la lista de aplicaciones e instalar `hr_attendance_no_tracking` (quitar el filtro Apps si es necesario).

Desactiva el tracking estándar de check_in, check_out, overtime_status y validated_overtime_hours. No borra el historial existente ni modifica los métodos de fichaje. No desactiva mensajes explícitos de otros módulos ni los campos técnicos de acceso.

Prueba: crear una asistencia ficticia, editar sus horas y comprobar que no aparecen nuevos cambios automáticos de dichos campos en el chatter. Verificar que se siguen calculando las horas trabajadas. Desinstalar el módulo para recuperar el tracking estándar, salvo otras personalizaciones. Los cambios no registrados durante su instalación no se reconstruyen.
