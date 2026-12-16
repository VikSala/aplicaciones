# ÓPTIMA — Partes de trabajo asignados · Odoo 18 Community

**Versión: 18.0.1.6.2** (actualización desde 18.0.1.6.1).

## Funcionamiento

- Administración asigna usuarios en `project.task.user_ids` (Personas asignadas). Se resuelven por `hr.employee.user_id`, compañía y autorización de la tarjeta del portal. Debe haber un PV confirmado asociado a la tarea o a su proyecto, y la tarea debe estar activa y no cerrada/cancelada.
- La primera asignación genera un parte de hoy, vacío y editable. Si el operario ya tiene parte de hoy en otra tarea, la nueva asignación se programa para mañana. La última asignación recibida es la planificación vigente del empleado. El parte actual no se modifica al añadirlo a otra tarea; **no hace falta quitarlo de la tarea de hoy para preparar la de mañana**.
- Una tarea con varios operarios disponibles comparte un único parte diario. Si se retira uno, los datos comunes se conservan; solo se retira su acceso y su firma. Si no queda ninguno, se elimina el borrador. Si la tarea se mantiene asignada, se genera un nuevo parte cada día, incluidos fines de semana, hasta desasignar, archivar o finalizar la tarea.
- Retirar un operario de un borrador editado requiere una confirmación administrativa. Al guardar el campo de asignados estándar, Odoo revierte el cambio y ofrece abrir un asistente de confirmación. También se puede utilizar el botón **Gestionar operarios / partes** junto a Personas asignadas. Revisar el aviso y marcar la aceptación antes de confirmar. Cancelar no altera las asignaciones guardadas. Si se editaban otros campos en el formulario al aparecer el aviso, deben guardarse de nuevo aparte.
- El portal no puede crear, eliminar, cambiar de PV, tarea, modalidad ni modificar participantes. Todas esas rutas se bloquean también en servidor. Cada participante puede editar el mismo registro; solo la firma personal queda vinculada al firmante. **Restablecer parte** vacía los datos de todos los participantes tras confirmación, sin borrar el número, fecha, PV, tarea ni participantes.
- Sincronización automática mediante consulta RPC autorizada cada 2 segundos mientras la pantalla está visible. No requiere configuración adicional de WebSocket. Es casi en tiempo real (no push). Las consultas pasivas no deben extender el vencimiento de la sesión PIN. Los cambios se fusionan por campo y por línea, con comprobación de la versión de restablecimiento y comparación con el valor que vio el usuario. Ante un conflicto no se sobrescribe silenciosamente; **Actualizar ahora** permite cargar la versión actual tras confirmar el descarte de cambios locales pendientes. Las firmas personales de cada usuario se mantienen separadas.
- La activación diaria tiene un cron independiente del cierre e integración. Con `00:00`, el parte anterior deja de ser editable al llegar la medianoche de Madrid y el nuevo aparece al ejecutarse el cron (normalmente en el siguiente minuto). El nuevo parte no espera a que termine una transferencia S3 o a que se resuelva un error de PDF. Si el cierre se ha configurado antes de medianoche, después de esa hora se programa para mañana.
- Se admite guardar un horario incompleto durante el día. Al vencer el plazo, un parte sin horarios válidos se cierra con aviso, se archivan el PDF y el multimedia, y no se generan horas ficticias ni se reintenta indefinidamente el cálculo de horas. El estado de integración será `Sin horarios válidos` una vez archivado el PDF. Administración puede revisar y corregir el parte y volver a procesarlo; revisar también el PDF archivado tras una corrección.
- Se mantiene la configuración por departamento, autenticación PIN, previsualización, compartir PDF, cierre automático, imputación válida de horas y S3. No se modifica `hr_attendance_employee_portal` ni se crean nuevas URL personales.

## Actualización y asignaciones anteriores

1. Haz copia de seguridad de PostgreSQL, filestore y directorio privado de temporales. Instala primero en una copia de pruebas. **No desinstales** el módulo anterior.
2. Sustituye la carpeta `hr_employee_work_report`. Mantén las dependencias actuales, incluido `aglow_s3_attachment_storage` 18.0.1.0.5. Reinicia Odoo, actualiza el módulo (`-u hr_employee_work_report -d NOMBRE_BD --stop-after-init` con la configuración habitual) y reinicia el servicio normal.
3. Recarga el navegador móvil sin caché. Comprueba los permisos de la tarjeta en Empleados > Departamentos, la relación usuario-empleado y el PV de cada tarea.
4. Revisa las acciones planificadas **ÓPTIMA: activar partes asignados** (nueva, cada minuto), cierre, subida S3, recuperación de adjuntos y limpieza de temporales.
5. En la primera ejecución del nuevo cron se inicializa la planificación de asignaciones existentes cuando hay una sola tarea activa elegible, o cuando el parte de hoy identifica inequívocamente una de ellas. Si un operario tiene varias tareas activas sin parte de hoy, no se elige arbitrariamente: el cron registra un aviso en el log. Abre la tarea correcta y usa **Gestionar operarios / partes** para confirmar la asignación. Este botón también inicializa un operario previamente asignado sin planificación. Los partes históricos no se reescriben.

## Comprobación funcional en entorno de pruebas

1. Asigna un usuario técnico a una tarea con PV confirmado: aparece un parte individual vacío, sin botón de creación.
2. Asigna un segundo usuario disponible a esa tarea: ambos deben abrir el mismo ID de parte colectivo desde dos sesiones PIN independientes.
3. Cambia observaciones en un móvil y materiales en el otro. Ambos cambios deben persistir y reflejarse tras la sincronización. Prueba la edición simultánea del mismo campo, desconexión y reconexión.
4. Prueba subir fotos simultáneamente, firmar con cada usuario, preparar PDF y resetear el parte desde un participante. El segundo dispositivo debe ver el contenido vacío y los mismos datos de asignación. Prueba una subida en curso durante el reset.
5. Desasigna un usuario de un colectivo editado: cancela primero y verifica que no cambia nada; luego confirma y verifica que se conserva el contenido compartido, retirando solo acceso y firma. Repite con el último participante, verificando el aviso y la eliminación. En un parte vacío no debe solicitar pérdida de datos.
6. Asigna a un operario con parte de hoy a otra tarea sin retirar la anterior: debe aparecer mañana, y repetirse diariamente mientras siga asignado. Verifica una desasignación de mañana antes de que se active.
7. Comprueba el cierre de un parte con horas válidas y otro vacío: PDF, una imputación por participante solo si hay horas válidas, y transferencia S3 según la infraestructura existente. Confirma que el nuevo día no se bloquea por un error de S3.
8. Revisa la actualización de activos históricos, las tareas ambiguas y las compañías. Comprueba que las rutas antiguas de creación, cambio de asignación y borrado rechazan peticiones directas desde el portal.

## Pruebas y alcance

Se incluyen pruebas `TransactionCase` en `tests/test_assignment.py` para ejecutar con `--test-enable --test-tags /hr_employee_work_report` en una base de pruebas. Se han comprobado estáticamente Python, JavaScript, XML, manifiesto, ACL y correspondencia de métodos OWL. No se ha ejecutado Odoo, PostgreSQL, el motor QWeb/OWL real, wkhtmltopdf ni S3 en el entorno de preparación; validar antes de producción.

## Infraestructura y límites

- Archivos admitidos: JPEG, PNG, GIF, WEBP, HEIC/HEIF, BMP; MP4, MOV, M4V, WEBM, 3GP, MKV; MP3, M4A, AAC, WAV, OGG, OPUS y FLAC. No se admiten SVG, HTML, ZIP ni ejecutables.
- **200 MiB** por archivo, **1 GiB** por parte y un máximo de **30 archivos** por parte. La aplicación valida extensión y firma básica del contenido; no incluye antivirus.
- El proxy inverso debe permitir solicitudes grandes (por ejemplo, configurar adecuadamente `client_max_body_size` en Nginx), además de tener tiempos de espera y espacio temporal suficientes. Una carga interrumpida debe reiniciarse desde el móvil: no hay reanudación del POST móvil. Los vídeos grandes se transfieren del servidor a S3 con multipart (sin cargarlos completos en RAM).
- Los temporales residen en `data_dir/optima_work_report_staging/<hash-base-de-datos>/`, fuera del filestore habitual, con permisos privados. **El directorio debe ser persistente y estar compartido por los workers que atienden el portal y ejecutan el cron**, especialmente en instalaciones con varios servidores. No lo borres manualmente mientras haya partes pendientes. Asegura una copia de seguridad adecuada si necesitas recuperación ante fallos antes del cierre.
- La configuración de S3 **Production Only** del módulo externo debe permitir escrituras en el entorno donde hagas las pruebas, o los archivos permanecerán temporalmente con error de reintento.
- El modelo de S3 suministrado se consulta, **pero no se modifica ni se redistribuye**. El proceso de subida evita su ruta de carga completa de binarios `datas` para admitir ficheros multimedia grandes; registra metadatos compatibles de Odoo tras verificar el objeto S3.


### 18.0.1.6.1 — Cuestionario inicial de partes asignados

- El primer acceso a un parte nuevo abre el cuestionario original, sin solicitar PV, tarea, modalidad ni operarios. El cuestionario usa el registro ya asignado y las mismas rutas de autoguardado y sincronización colaborativa.
- El indicador `questionnaire_completed` se guarda en el parte al pulsar «Ver resumen» después del último paso. No cierra el parte ni modifica el plazo de edición. Todos los participantes acceden al resumen una vez completado; si ya estaban en el cuestionario, pueden terminarlo sin perder su pantalla actual.
- Si se sale antes de terminar, los datos guardados se conservan; al volver, el cuestionario comienza por el primer paso con esos datos. Restablecer el parte reinicia el cuestionario para todos.
- Al actualizar desde 18.0.1.6.0, los borradores existentes con contenido conservan el acceso directo al resumen; los vacíos pasan al cuestionario. No se modifican las asignaciones ni el histórico.
- Prueba manual: abrir un parte nuevo, comprobar las preguntas condicionales, salir y volver, completar el cuestionario, abrir desde otro participante y restablecer. Verificar que se siguen sincronizando cambios y que los partes cerrados no cambian.

### 18.0.1.6.2 — Desplazamientos imputables

- Las horas nuevas de `account.analytic.line` incluyen la unión de los intervalos de trabajo y los desplazamientos activados. Ejemplo: salida 07:45, llegada 08:30, trabajo 08:30–14:00 = 6,25 horas por participante. No se duplican solapamientos ni se imputan pausas sin actividad.
- Se permiten desplazamientos incompletos durante el autoguardado; para finalizar el cuestionario o imputar horas deben tener salida y llegada válidas del mismo día. Si faltan datos al cierre, se conserva el comportamiento de integración incompleta sin horas ficticias.
- No se recalculan imputaciones ya creadas, no se cambian fichajes ni el PDF. Los desplazamientos desactivados no cuentan. No se admiten tramos que crucen medianoche.


### 18.0.1.6.3 — Selección del vehículo de flota

- Dependencia estándar `fleet`. El cuestionario y Datos generales del portal ofrecen un selector de vehículos activos en el estado estándar Registrado, ordenados por matrícula, de la compañía del PV o compartidos (sin compañía). No se filtra por conductor. Si no se ha utilizado vehículo, puede dejarse sin seleccionar.
- Se persiste `vehicle_id` (Many2one a `fleet.vehicle`) y una identificación histórica (`vehicle_name`, matrícula y modelo). Se mantiene el PDF existente y el historial de texto sin migrar ni intentar adivinar coincidencias. Si un vehículo se archiva, cambia de estado o desaparece, la identificación ya guardada se conserva; no puede seleccionarse de nuevo como vehículo disponible.
- La ruta autorizada de edición verifica el identificador contra el dominio de flota y usa la misma revisión y control de conflictos de los demás campos. No se conceden permisos de gestión de flota a los empleados; se transmiten únicamente ID y etiqueta. El backend muestra el texto histórico y permite seleccionar desde el parte a quienes ya tienen permisos de flota. Restablecer el parte limpia el vínculo y la identificación.
- Prueba manual: abrir un parte nuevo y comprobar las matrículas de Registrado; seleccionar, continuar, regresar al resumen y cambiar el vehículo desde otro participante. Verificar la sincronización, PDF, restablecimiento, vehículos archivados y partes antiguos. No se alteran el cálculo de horas, asignaciones ni el cierre.
