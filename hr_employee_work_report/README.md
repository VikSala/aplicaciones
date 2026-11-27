# ÓPTIMA — Partes diarios (Odoo 18 Community, fase 6)

Versión `18.0.1.4.0`. Dependencias: `hr_attendance_employee_portal`, `sale_project`, `hr_timesheet`.

## Funcionalidades

- Cuestionario móvil, edición por secciones, borradores diarios y partes colectivos.
- **Materiales:** el **SKU es obligatorio** y la **descripción es opcional**, en interfaz y servidor. Las líneas antiguas sin SKU deben corregirse cuando se editen; no se altera su contenido durante la actualización.
- Bloqueo por fecha local `Europe/Madrid` al llegar las 00:00.
- Acción programada cada minuto: cierra borradores vencidos y procesa los partes cerrados que deban integrarse.
- PDF corporativo QWeb (datos, trabajos, firmas, materiales, albaranes y observaciones), impresión desde Odoo y vista previa desde el móvil **sin cerrar el borrador**.
- **Un parte de horas `account.analytic.line` por cada operario participante y parte**, vinculado a la tarea y el proyecto. El tiempo es la suma de los intervalos *Inicio/Fin 1* y, cuando corresponda, *Inicio/Fin 2*. No se suman desplazamientos ni fichajes.
- PDF único `ir.attachment` asociado a la tarea `project.task`, visible también mediante el vínculo del parte de trabajo y de sus imputaciones de horas.
- Controles de idempotencia y reintento si falla la creación del PDF o de horas; registra el motivo del error por parte.

## Reglas de cálculo de horas

Es obligatorio un intervalo Inicio 1 / Fin 1 válido. Inicio 2 / Fin 2 solo si se activó el segundo intervalo. Dentro del parte diario, el fin debe ser posterior al inicio, los intervalos no pueden solaparse y no se admiten horas incompletas. Los horarios cruzando medianoche **aún no están contemplados**. Si los datos no permiten generar horas, el parte queda cerrado y el error de integración se registra; el PDF puede archivarse de forma independiente.

Los operarios de un parte colectivo reciben **la misma duración**, según la decisión funcional acordada. La tabla de horas usa `unit_amount` en horas decimales. Si un empleado participa en varios partes, se genera una imputación por cada parte.

## Actualización desde fase 5

Actualizar este módulo sobre una copia de pruebas, nunca desinstalarlo si existen borradores o partes. Odoo instalará `hr_timesheet` si fuera necesario; el proyecto de la tarea debe permitir imputaciones de horas y disponer de la configuración analítica requerida.

**Seguridad de migración:** partes cerrados antes de instalar fase 6 no generan automáticamente nuevas horas, para evitar duplicidades con imputaciones manuales previas. Un responsable puede abrir un parte cerrado y pulsar **Procesar PDF y horas** para habilitarlo explícitamente. Los borradores que se cierren a partir de esta versión se integrarán de forma automática.

La previsualización PDF requiere una sesión válida del PIN del participante. El PDF de un parte cerrado queda disponible desde la tarea y desde la ficha interna del parte. Las tareas programadas usan dos fases (cierre e integración) y reintentos sin duplicar relaciones ni archivos.

**Pendiente:** validación en una base real de Odoo 18 Community (módulos instalados, QWeb/wkhtmltopdf, permisos, generación de `account.analytic.line` y prueba de medianoche). No se ha ejecutado una instancia real en este entorno de desarrollo.


## Ajuste PDF - v18.0.1.4.1

- Cabecera del PDF con el logo del portal (sin sustituir el logotipo de empresa en Odoo).
- Forzada codificación UTF-8 en wkhtmltopdf solo para este informe.
- Tarea en fila completa sin floats y con ajuste de línea.
- Un recuadro de firma independiente por participante, con límite de tamaño de imagen.
- Saltos de página entre secciones y posibilidad de crecimiento vertical de firmas.
- Los PDF ya archivados no se modifican retroactivamente. La previsualización utiliza la plantilla nueva.
