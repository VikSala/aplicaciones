# ÓPTIMA — Parte de trabajo móvil · Odoo 18 Community

**Versión: 18.0.1.5.2**. Este módulo complementa `hr_attendance_employee_portal` y mantiene los partes accesibles desde su tarea, sin aplicación independiente.


## Nueva opción Compartir PDF (18.0.1.5.2)

- En **Editar borrador** aparecen **Previsualizar** y **Compartir** en dos columnas; **Eliminar borrador** aparece debajo, separado, únicamente para quien creó el parte.
- Al pulsar **Compartir**, se guardan las respuestas pendientes y se obtiene por la ruta existente un PDF actualizado, autorizado para el operario con PIN. **No se archiva ni se cierra el borrador**, ni se crean partes de horas.
- El archivo se mantiene únicamente en la memoria del navegador. La pantalla muestra **Compartir en el móvil** (menú nativo de aplicaciones) y **Descargar PDF**. El segundo toque en «Compartir en el móvil» es necesario para conservar la activación de usuario exigida por los navegadores.
- Se requiere **HTTPS** y un navegador compatible para compartir directamente un PDF a WhatsApp u otras apps. En `http://IP:puerto`, únicamente se ofrece **Descargar PDF** para compartirlo manualmente. `localhost` puede considerarse contexto seguro, pero eso no garantiza soporte de archivos en todos los navegadores.
- El PDF se obtiene únicamente desde una ruta previamente protegida por sesión PIN y pertenencia al parte. No se crea un link de descarga público ni se cambia el módulo S3.
- Si hay partidas/materiales/albaranes escritos pero aún sin «Añadir», se avisa para que se guarden antes de generar la copia a compartir.
- Versión de ejemplo: actualizar con `-u hr_employee_work_report`, reiniciar, recargar navegador; **no generar nuevas URLs**.

## Novedades

- Última sección **Añadir adjuntos** en el cuestionario y en el acordeón de edición. Admite fotos, vídeos y audios, con selección múltiple y carga **secuencial desde el móvil**.
- Los archivos se guardan en una **zona privada temporal del servidor**, NO en `ir.attachment` ni en S3 durante el borrador. Pueden visualizarse o eliminarse antes del cierre.
- El cierre automático se configura en **Ajustes → Opciones generales → Partes de trabajo ÓPTIMA**, campo editable **Hora de cierre automático (HH:MM)**, por defecto `00:00` (Europe/Madrid).
- La hora elegida se fija individualmente en los nuevos partes. Los cambios de ajustes no modifican borradores existentes. Los borradores anteriores a esta versión conservan la medianoche.
- Tras el cierre, un cron selecciona **UN archivo** por ejecución (cada minuto) y lo sube por streaming multipart a S3 mediante el cliente S3 configurado en el módulo `aglow_s3_attachment_storage`. El archivo definitivo se relaciona con `project.task` y se verifica su existencia antes de borrar el temporal.
- Los fallos de S3 permanecen pendientes y se reintentan con retardo creciente. Un segundo cron recorre y recupera **adjuntos ordinarios de Odoo que se quedaron en el filestore local** por una caída de S3, con verificación HEAD antes de limpiar.
- Los adjuntos multimedia no se listan en el PDF del parte; quedan asociados a la tarea del PV una vez procesados.

## Antes de actualizar

1. Realiza una **copia de seguridad** de PostgreSQL y del filestore del Odoo de pruebas. No desinstales el módulo anterior.
2. Asegúrate de tener **`aglow_s3_attachment_storage` 18.0.1.0.5** instalado y funcionando. Se añade como dependencia explícita para poder utilizar sus métodos S3 y preservar la configuración existente.
3. Sustituye la carpeta `hr_employee_work_report`, reinicia el servicio, actualiza el módulo desde Aplicaciones y recarga el móvil sin caché.
4. Comprueba en **Ajustes → General → Partes de trabajo ÓPTIMA** que la hora sea `00:00` o ajusta el valor HH:MM. Los cambios afectarán únicamente a partes nuevos.
5. En **Ajustes → Técnico → Automatización → Acciones planificadas** revisa estas acciones activas:
   - `ÓPTIMA: cierre de partes de trabajo vencidos` (ya existente, cada minuto).
   - `ÓPTIMA: subir un adjunto del parte a S3` (nuevo, cada minuto).
   - `ÓPTIMA: recuperar adjunto local pendiente de S3` (nuevo, cada 5 minutos).
   - `ÓPTIMA: limpiar temporales huérfanos de partes` (nuevo, cada 12 horas).

## Infraestructura y límites

- Archivos admitidos: JPEG, PNG, GIF, WEBP, HEIC/HEIF, BMP; MP4, MOV, M4V, WEBM, 3GP, MKV; MP3, M4A, AAC, WAV, OGG, OPUS y FLAC. No se admiten SVG, HTML, ZIP ni ejecutables.
- **200 MiB** por archivo, **1 GiB** por parte y un máximo de **30 archivos** por parte. La aplicación valida extensión y firma básica del contenido; no incluye antivirus.
- El proxy inverso debe permitir solicitudes grandes (por ejemplo, configurar adecuadamente `client_max_body_size` en Nginx), además de tener tiempos de espera y espacio temporal suficientes. Una carga interrumpida debe reiniciarse desde el móvil: no hay reanudación del POST móvil. Los vídeos grandes se transfieren del servidor a S3 con multipart (sin cargarlos completos en RAM).
- Los temporales residen en `data_dir/optima_work_report_staging/<hash-base-de-datos>/`, fuera del filestore habitual, con permisos privados. **El directorio debe ser persistente y estar compartido por los workers que atienden el portal y ejecutan el cron**, especialmente en instalaciones con varios servidores. No lo borres manualmente mientras haya partes pendientes. Asegura una copia de seguridad adecuada si necesitas recuperación ante fallos antes del cierre.
- La configuración de S3 **Production Only** del módulo externo debe permitir escrituras en el entorno donde hagas las pruebas, o los archivos permanecerán temporalmente con error de reintento.
- El modelo de S3 suministrado se consulta, **pero no se modifica ni se redistribuye**. El proceso de subida evita su ruta de carga completa de binarios `datas` para admitir ficheros multimedia grandes; registra metadatos compatibles de Odoo tras verificar el objeto S3.

## Prueba funcional sugerida

1. Crea un parte en la URL personal con PIN, elige el PV y la tarea, y completa los pasos del cuestionario hasta **Añadir adjuntos**.
2. Adjunta una imagen, un audio y un vídeo pequeño. Comprueba progreso, visualización y eliminación de uno de ellos. Sal y vuelve a entrar: deberían mantenerse los restantes.
3. Desde el segundo operario del mismo parte colectivo, comprueba que ve los mismos adjuntos.
4. En pruebas, configura una hora futura próxima, **crea un nuevo borrador después de guardar ese ajuste** y deja que venza. Confirma el bloqueo del portal, el cierre y, después, la transferencia S3 del primer archivo.
5. Verifica que los ficheros aparecen como adjuntos en la tarea de Proyecto, que los objetos existen en el bucket y que el temporal se elimina en el siguiente cron.
6. Interrumpe temporalmente las credenciales de S3 y verifica que el adjunto conserva el estado de error y que vuelve a intentarse sin duplicar registros tras recuperar la conexión.
7. Comprueba que **Partes de trabajo** sigue sin aparecer como aplicación independiente.

> **Validación**: sintaxis Python y JavaScript, XML, integridad de manifiesto y pruebas aisladas de fecha límite, horario de verano y firmas de archivo. No se han ejecutado Odoo, PostgreSQL, el renderizador PDF ni un S3 real en este entorno. Se debe validar en la instancia de pruebas antes de producción.


## Acceso por departamento – 18.0.1.5.5

- La tarjeta **Parte de trabajo** solo aparece para los departamentos a los que el administrador haya asignado esa tarjeta.
- Durante la actualización se intenta asignar **una única vez** la tarjeta a los departamentos cuyo nombre sea `Técnico` (comparación insensible a mayúsculas y tildes). Si no existe ninguno, el administrador debe asignarlo manualmente en la ficha del departamento.
- Después de la configuración inicial, las actualizaciones **no modifican** la asignación del administrador.
- Las rutas públicas, previsualizaciones PDF y archivos multimedia comprueban de nuevo el departamento autorizado, también si había una sesión PIN abierta.
- Un empleado que pase a otro departamento no podrá abrir sus borradores desde el portal mientras no tenga permiso para la tarjeta, aunque siga siendo participante. Los responsables podrán seguir gestionando el parte desde Odoo.
- Las funciones de integración nocturna, horas y S3 no cambian.
