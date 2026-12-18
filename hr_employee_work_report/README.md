# ÓPTIMA — Partes de trabajo asignados · Odoo 18 Community

**Versión 18.0.1.7.1** · Actualización desde 18.0.1.7.0

## Publicación automática en Conversaciones

1. Comprueba en la base de destino que el canal General de Conversaciones es el registro 1 de `discuss.channel`. Se usa el ID indicado, sin buscar por nombre ni elegir otro destino. Cada empleado necesita su propio usuario interno activo con permiso para publicar en ese canal. Todos sus miembros podrán consultar los PDF, incluidas las firmas que contengan.
2. Una vez completados los cuestionarios de todos los PV, el empleado revisa su diario y rellena las pausas opcionales. **Finalizar parte diario** guarda las pausas y prepara los PDF para su publicación automática. Si no hubo pausas, deja los cuatro campos vacíos. Consultar el resumen o descargarlo como borrador no inicia el envío. Espera al aviso de finalización, ya que preparar varios PDF puede llevar unos segundos. Si falla la preparación, corrige el problema y vuelve a finalizar.
3. Cada documento se publica como un mensaje con un PDF. Los individuales y el diario llevan la identidad del instalador. Al finalizar el primer participante se guardan el PDF colectivo y la identidad de su último editor del portal. El resto de participantes reutilizan ese único envío. Se incluyen cambios de datos, partidas, materiales, albaranes, firmas y multimedia. Leer, sincronizar, repetir un guardado sin cambios o finalizar el diario no cambia la autoría. El canal no recibe por separado fotos ni vídeos.
4. La acción **ÓPTIMA: publicar partes finalizados en General** se ejecuta cada minuto. El portal muestra el estado, y Administración puede revisar los errores desde los diarios de la tarea. Cada documento tiene un envío independiente. Si falla una publicación se reintenta a los cinco minutos. Al publicar se elimina la copia temporal del PDF y se conserva la referencia al mensaje. Eliminar el mensaje no programa un reenvío.
5. Los partes de visita siguen admitiendo correcciones hasta su cierre habitual. Los PDF ya preparados para el canal conservan su contenido original. Si cambia el resumen de la jornada, por ejemplo por un nuevo PV, hay que volver a finalizarlo. Se publica la nueva versión del diario y los partes de visita aún no preparados. La publicación no cambia las imputaciones, el cierre o el archivado en la tarea.
6. La actualización no envía documentos históricos. En colectivos cumplimentados antes de instalar esta versión se desconoce el último editor. En ese caso debe producirse una edición real desde el portal de un participante antes de finalizar. Es preferible actualizar antes de empezar la jornada.

### Prueba recomendada en una copia de Odoo

Asigna un PV compartido a Ana y Luis y otro individual a Ana. Haz que Luis edite el colectivo en último lugar. Ana finaliza primero. Después, Ana vuelve a editar ese colectivo y Luis finaliza su diario. Comprueba en el canal de pruebas que aparecen cuatro PDF en total, uno colectivo a nombre de Luis con el contenido anterior a la segunda edición de Ana, uno individual de Ana y dos diarios personales. Repite la acción planificada y comprueba que no hay duplicados.

## Planificación y parte diario

- Administración indica **Personas asignadas** y **Fecha de visita** en la tarea vinculada a un PV confirmado. Una tarea sin fecha no genera visitas. Cada tarea tiene una fecha, sin repetición automática. Para planificar varias visitas independientes al mismo PV, utiliza tareas distintas. Para volver a usar la tarea después del cierre, cambia su fecha.
- Se genera un parte de visita por tarea y día para los empleados habilitados del portal. Hoy aparece al guardar. Las visitas futuras aparecen en su fecha, según la hora de Madrid y el cron de activación. Para una tarea con varios operarios se comparte el cuestionario.
- Cambiar o quitar la fecha de una visita de hoy retira el borrador editable. Si tiene contenido se solicita confirmación. Los partes cerrados se mantienen.
- Cada instalador ve en el portal sus visitas de hoy. Al terminar el último cuestionario con horarios válidos, vuelve a la lista para consultar el resumen individual. Se puede marcar que el trabajo sigue pendiente y haber terminado el cuestionario. Nuevas asignaciones, cambios de participantes y restablecimientos actualizan el resumen.
- Cada fila del diario muestra el primer inicio y último fin de la visita, incluidos los desplazamientos activos. La ubicación usa la dirección de entrega del pedido, con el nombre como alternativa. Los compañeros y vehículos se agrupan sin duplicar registros. Almuerzo y comida son opcionales, personales y se guardan desde el resumen. No se deducen de huecos entre visitas. Las pausas son informativas. Introduce tramos separados para excluir descansos. Evita imputar el mismo trayecto en dos PV porque las horas se calculan por visita.
- El PDF diario se genera automáticamente mediante la acción programada **ÓPTIMA: PDF diario de instaladores** y se puede abrir inmediatamente en el portal. También se imprime desde la pestaña **Partes de trabajo ÓPTIMA → Partes diarios de los instaladores** de una tarea. Incluye toda la jornada de los participantes de esa tarea, visible a responsables de Proyecto o Asistencias de la compañía. No crea nuevas imputaciones. Se mantienen los PDF y horas por visita.

- Retirar un operario de un borrador editado requiere una confirmación administrativa. Al guardar el campo de asignados estándar, Odoo revierte el cambio y ofrece abrir un asistente de confirmación. También se puede utilizar el botón **Gestionar operarios / partes** junto a Personas asignadas. Revisar el aviso y marcar la aceptación antes de confirmar. Cancelar no altera las asignaciones guardadas. Si se editaban otros campos en el formulario al aparecer el aviso, deben guardarse de nuevo aparte.
- El portal no puede crear, eliminar, cambiar de PV, tarea, modalidad ni modificar participantes. Todas esas rutas se bloquean también en servidor. Cada participante puede editar el mismo registro; solo la firma personal queda vinculada al firmante. **Restablecer parte** vacía los datos de todos los participantes tras confirmación, sin borrar el número, fecha, PV, tarea ni participantes.
- Sincronización automática mediante consulta RPC autorizada cada 2 segundos mientras la pantalla está visible. No requiere configuración adicional de WebSocket. Es casi en tiempo real (no push). Las consultas pasivas no deben extender el vencimiento de la sesión PIN. Los cambios se fusionan por campo y por línea, con comprobación de la versión de restablecimiento y comparación con el valor que vio el usuario. Ante un conflicto no se sobrescribe silenciosamente; **Actualizar ahora** permite cargar la versión actual tras confirmar el descarte de cambios locales pendientes. Las firmas personales de cada usuario se mantienen separadas.
- La activación diaria tiene un cron independiente del cierre e integración. Con `00:00`, el parte anterior deja de ser editable al llegar la medianoche de Madrid y el nuevo aparece al ejecutarse el cron (normalmente en el siguiente minuto). El nuevo parte no espera a que termine una transferencia S3 o a que se resuelva un error de PDF. Si el cierre se ha configurado antes de medianoche, las visitas de hoy dejan de activarse después de esa hora.
- Se admite guardar un horario incompleto durante el día. Al vencer el plazo, un parte sin horarios válidos se cierra con aviso, se archivan el PDF y el multimedia, y no se generan horas ficticias ni se reintenta indefinidamente el cálculo de horas. El estado de integración será `Sin horarios válidos` una vez archivado el PDF. Administración puede revisar y corregir el parte y volver a procesarlo; revisar también el PDF archivado tras una corrección.
- Se mantiene la configuración por departamento, autenticación PIN, previsualización, compartir PDF, cierre automático, imputación válida de horas y S3. No se modifica `hr_attendance_employee_portal` ni se crean nuevas URL personales.

## Actualización y asignaciones anteriores

1. Haz copia de seguridad de PostgreSQL, filestore y directorio privado de temporales. Instala primero en una copia de pruebas. **No desinstales** el módulo anterior.
2. Sustituye la carpeta `hr_employee_work_report`. Mantén las dependencias actuales, incluido `aglow_s3_attachment_storage` 18.0.1.0.5. Reinicia Odoo, actualiza el módulo (`-u hr_employee_work_report -d NOMBRE_BD --stop-after-init` con la configuración habitual) y reinicia el servicio normal.
3. Recarga el navegador móvil sin caché. Comprueba los permisos de la tarjeta en Empleados > Departamentos, la relación usuario-empleado y el PV de cada tarea.
4. Revisa las acciones planificadas **ÓPTIMA: activar partes asignados** (nueva, cada minuto), cierre, subida S3, recuperación de adjuntos y limpieza de temporales.
5. La migración conserva los partes existentes. Usa la fecha futura más tardía de la planificación anterior de cada tarea o, en su defecto, hoy si hay un borrador de hoy. Revisa las tareas con varios operarios y asigna las fechas siguientes. Si solo había planes anteriores sin borrador actual, no se inventa una fecha. No se reconstruyen diarios históricos.

## Comprobación funcional en entorno de pruebas

1. Asigna un usuario técnico a una tarea con PV confirmado y fecha de hoy: aparece un parte individual vacío, sin botón de creación.
2. Asigna un segundo usuario disponible a esa tarea: ambos deben abrir el mismo ID de parte colectivo desde dos sesiones PIN independientes.
3. Cambia observaciones en un móvil y materiales en el otro. Ambos cambios deben persistir y reflejarse tras la sincronización. Prueba la edición simultánea del mismo campo, desconexión y reconexión.
4. Prueba subir fotos simultáneamente, firmar con cada usuario, preparar PDF y resetear el parte desde un participante. El segundo dispositivo debe ver el contenido vacío y los mismos datos de asignación. Prueba una subida en curso durante el reset.
5. Desasigna un usuario de un colectivo editado: cancela primero y verifica que no cambia nada; luego confirma y verifica que se conserva el contenido compartido, retirando solo acceso y firma. Repite con el último participante, verificando el aviso y la eliminación. En un parte vacío no debe solicitar pérdida de datos.
6. Asigna un segundo PV para hoy y otro para mañana. Comprueba que hoy salen dos, que el resumen se activa al completar ambos, y que mañana solo aparece el tercero. Verifica las pausas, la descarga y los permisos de dos empleados con jornadas distintas.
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
