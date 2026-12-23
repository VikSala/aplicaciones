# Plataforma de Control v0.9.0 — Calendarios propios (primera entrega)

## Principio arquitectónico

Los calendarios pertenecen a Plataforma de Control, **no a Odoo**. Una empresa de la plataforma (`calendar_workspaces`) puede existir sin ninguna conexión ERP, tener uno o varios calendarios (`platform_calendars`) y asociar opcionalmente varias conexiones Odoo (`calendar_workspace_connections`). No se escriben eventos en Odoo.

Se añaden tablas nuevas con `Base.metadata.create_all()` durante el arranque; **sin Alembic y sin alterar los modelos/tables de controles anteriores**. El rol PostgreSQL de la aplicación necesita permiso `CREATE` en su esquema. Es importante hacer copia de seguridad antes de actualizar.

## Funcionalidad entregada

- Entrada **Calendarios** en menú lateral.
- Espacios de empresa independientes de las conexiones Odoo; se crea un calendario «General» al dar de alta una empresa.
- Calendarios adicionales y vista global de todas las empresas, así como filtros por empresa y calendario.
- Vistas **mes, semana, día y agenda**; maquetación responsive para navegador móvil.
- Eventos de tipo cita, reunión, tarea o recordatorio, con descripción, ubicación, inicio/fin, estados confirmado/provisional/cancelado, y opción de bloquear disponibilidad.
- Repeticiones diarias o semanales, expandidas a eventos individuales por un máximo de un año. La edición/eliminación afecta solamente a la ocurrencia seleccionada.
- URL privada exclusiva `/calendarios/<uuid>` por calendario, que requiere sesión autenticada y acceso autorizado. **Una URL no es un token de autorización.**
- Miembros de una empresa: propietario, editor o lector. Solo el propietario puede compartir o retirar accesos; los editores gestionan calendarios y eventos; los lectores consultan.
- API autenticada para consultar eventos y disponibilidad, crear, actualizar y borrar. Validación de intervalos, límites de consultas, comprobación de solapes y protección transaccional con advisory lock PostgreSQL para reservas concurrentes de un mismo calendario.
- `request_key` opcional para solicitudes de creación idempotentes (útil como preparación para agentes externos).
- Auditoría básica de altas, cambios y bajas de eventos.
- Vista de próximos recordatorios dentro de la plataforma, con consulta autenticada (`GET /calendar-reminders`, por defecto 7 días). No se generan avisos externos automáticos.
- Asociación opcional de conexiones Odoo por empresa, **solo como referencia**; sin importar, exportar ni sincronizar eventos.

## Endpoints principales

Todas las rutas empiezan por `/api/v1`. Se requiere sesión y `x-csrf-token` para operaciones de escritura.

| Método | Ruta | Función |
|---|---|---|
| GET / POST | `/workspaces` | Listar / crear empresas de calendario |
| PATCH | `/workspaces/{id}` | Renombrar empresa (propietario) |
| GET / POST | `/workspaces/{id}/members` | Listar / añadir o cambiar miembros |
| DELETE | `/workspaces/{id}/members/{user_id}` | Retirar permisos |
| GET / POST | `/workspaces/{id}/calendars` | Listar / crear calendarios |
| GET / PATCH | `/calendars/{id}` | Consultar / modificar calendario |
| GET | `/calendars/{id}/events?start=...&end=...` | Agenda por rango (máximo 93 días) |
| GET | `/calendars/{id}/availability?start=...&end=...` | Bloqueos / disponibilidad |
| POST | `/calendars/{id}/events` | Crear evento o serie; `request_key` opcional |
| GET / PATCH / DELETE | `/calendars/{id}/events/{event_id}` | Consultar / editar / borrar ocurrencia |
| GET | `/calendar-reminders` | Próximos recordatorios del usuario autenticado |
| GET | `/calendars/{id}/audit` | Últimos 100 registros de auditoría |
| GET | `/workspaces/{id}/odoo-connections` | Consultar asociación opcional |
| POST / DELETE | `/workspaces/{id}/odoo-connections/{connection_id}` | Vincular / desvincular conexión |

**Ejemplo de reserva API** (requiere cookies de sesión y el CSRF correspondiente):

```json
{
  "title": "Visita comercial",
  "start_at": "2026-12-02T10:00:00+01:00",
  "end_at": "2026-12-02T11:00:00+01:00",
  "kind": "appointment",
  "status": "confirmed",
  "blocks_availability": true,
  "reminder_minutes": null,
  "request_key": "llamada-ia-futuro-00000001"
}
```

La creación devuelve **HTTP 409** si colisiona con un evento confirmado o provisional que bloquea disponibilidad. Los recordatorios y tareas pueden configurarse para no bloquearla. `availability` devuelve intervalos ocupados sin los títulos privados de los eventos.

## Qué NO incluye esta primera entrega

- **No** hay notificaciones push, email ni envío programado automático: los recordatorios se muestran en la agenda web mientras se consulta la plataforma, pero **no se envían avisos fuera del calendario**.
- **No** hay PWA instalable, funcionamiento offline, invitaciones por correo o invitaciones a asistentes.
- **No** hay sincronización bidireccional con Google/Apple/Odoo, CalDAV, ICS ni recursos adjuntos.
- **No** hay credenciales de API para IA telefónica: por seguridad, todavía se utiliza autenticación de usuario y protección CSRF. La futura IA tendrá permisos/credenciales propios, límites de operación, auditoría y confirmación de la reserva.
- **No** hay una UI de edición masiva de series recurrentes ni gestión de recursos complejos (empleados/salas) como restricciones independientes entre calendarios. Las colisiones se comprueban por calendario.
- Las zonas horarias se guardan por calendario; en esta primera interfaz las fechas se introducen y muestran según la zona horaria del **dispositivo** del usuario. La API exige fechas con zona horaria, persiste UTC y mantiene la hora local para recurrencias.
- **No** se ha probado contra tu PostgreSQL de producción ni se ha podido completar una compilación de Next.js por falta de dependencias npm instaladas en el entorno de pruebas. Sí se han comprobado la sintaxis TSX y los tests disponibles.

## Instalación y validaciones recomendadas

1. Hacer copia de seguridad de PostgreSQL y conservar el archivo `.env` de producción. No copiar bases de datos ni `.env` desde el ZIP.
2. Sustituir la aplicación por el ZIP completo de v0.9.0 y ejecutar `docker compose up --build -d`.
3. Acceder a **Calendarios**, crear la empresa «OPTIMA B2B» y confirmar que existe «General».
4. Crear una cita y consultar las cuatro vistas; comprobar un solape (`409`), modificar y eliminar.
5. Crear una segunda cuenta, compartir acceso como lector y verificar que no puede escribir; cambiarla a editor y verificar que puede crear citas.
6. Comprobar URL directa `/calendarios/<id>` con y sin autorización; validar móvil y cambios de hora de verano sobre la instalación real.
7. Asociar una conexión Odoo y comprobar que el calendario funciona cuando esa conexión está desconectada.

Las tablas añadidas no modifican ni borran datos antiguos. No se ha realizado ninguna migración.
