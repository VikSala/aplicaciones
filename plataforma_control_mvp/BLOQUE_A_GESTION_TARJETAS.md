# Bloque A — Gestión avanzada de tarjetas (v0.6.0)

Actualización del proyecto original v0.5.0. **No se cambian las tablas de PostgreSQL ni se requiere ninguna migración.** Se respetan usuarios, sesiones, conexiones, tarjetas y sus identificadores existentes.

## Novedades

- **Editar tarjetas** desde el panel o desde su detalle: nombre, tipo de control, conexión de origen, compañía y filtros Odoo. Los cambios meramente visuales conservan snapshots.
- **Duplicar tarjetas** junto a la tarjeta de origen: copia tipo, conexión, compañía y filtros, con otro ID y nombre «Copia de …». No hereda snapshots ni reglas de alerta. Encola su propia sincronización.
- **Cambiar orden** con botones ↑ / ↓ desde el resumen general. Se refleja también en la barra lateral. La API valida que solo se incluyan tarjetas propias y no haya IDs repetidos.
- **Seleccionar registros Odoo por nombre** en lugar de introducir IDs manualmente: compañías, usuarios Odoo que reciben tareas, empleados asociados a los partes de horas y proyectos activos. Los selectores leen mediante XML-RPC de solo lectura con el usuario real de la conexión; `hr.employee` puede ser inaccesible si ese usuario no dispone de permisos.
- **Filtrar por proyecto** en Instalaciones y Trabajo remoto, además de los filtros previos por usuario/empleado. En Instalaciones filtra el proyecto visible; en Trabajo remoto filtra tareas y partes de horas por `project_id`. E-Commerce no incorpora filtro de proyecto.
- Los selectores están acotados a 500 resultados por lista; si una cuenta tiene más, se notifica. Las selecciones ya guardadas se conservan aunque no estén en la lista actual. Los permisos efectivos de Odoo se mantienen.

## Tratamiento de cambios y datos anteriores

- Renombrar o reordenar una tarjeta **no borra ni modifica** snapshots ni alertas.
- Cuando cambia su **tipo, conexión, compañía o filtros**, se solicita confirmación en la interfaz, se borran los snapshots anteriores de **esa tarjeta únicamente** para no atribuir cifras del origen anterior al nuevo, se eliminan los eventos de alerta anteriores de esa tarjeta y se encola una nueva sincronización. Las reglas de alerta se conservan si no cambia el tipo; al cambiar de tipo, también se borran sus reglas, ya que pertenecen a otras métricas.
- No se permite modificar el origen de una tarjeta mientras una sincronización de esta sigue en curso: el servidor responde 409 y se puede reintentar cuando termine. Las sincronizaciones pendientes de la configuración antigua se sustituyen por una nueva.
- Las tarjetas duplicadas se sincronizan de forma separada; no se implementa todavía la reutilización de lecturas ni la sincronización incremental.
- Se recomienda **hacer copia de seguridad antes de actualizar**, especialmente si se prevé cambiar origen/filtros en tarjetas con históricos relevantes.

## Despliegue desde v0.5.0

1. Realizar copia de seguridad de PostgreSQL y del `.env` existente.
2. Descomprimir y reemplazar el código, **sin sobrescribir ni eliminar tu `.env`** (el paquete no incluye valores secretos, solo `.env.example`).
3. Desde el directorio de `docker-compose.yml`, ejecutar `docker compose up --build -d` y luego `docker compose ps`.
4. Acceder al resumen y comprobar que aparecen las tarjetas previas. Probar edición del título, duplicación, botones de orden y carga de opciones Odoo.
5. Probar los filtros de compañía/proyecto con una conexión que tenga acceso real a Odoo 18.

**No** ejecutar `docker compose down -v`. No hay cambios de estructura de base de datos.

## Pruebas y límites de la entrega

- Backend: pruebas automatizadas con pytest (incluidas nuevas pruebas para edición, orden, duplicación, permisos, actualización del origen y filtros de proyecto).
- Frontend: pruebas de regresión con `npm test`, comprobación de sintaxis TSX.
- No se ha podido ejecutar compilación completa Next.js, integración con Docker ni comprobar las credenciales de Odoo reales desde este entorno. Valida en tu despliegue la visualización final y los permisos concretos del conector.

## Bloque B (acordado, no implementado aún)

- Sincronizar solo registros nuevos o modificados.
- Compartir lecturas cuando dos tarjetas utilicen **exactamente el mismo origen y los mismos permisos**.
- Conservar históricos más útiles.
- Gestionar archivados y eliminaciones.

**No incluir Alembic ni migraciones** en el alcance planificado de este bloque.
