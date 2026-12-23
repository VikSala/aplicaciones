# Plataforma de Control v1.0.0 — API de agentes IA e interoperabilidad ICS

Cuarta entrega del proyecto **Calendarios propios** sobre **v0.9.3**. La agenda es propiedad de Plataforma de Control: no depende de Odoo, Google ni Apple. Las pantallas, controles Odoo, calendarios, recursos, recordatorios, SMTP y PWA anteriores se conservan.

## Funcionalidades entregadas

### 1. Integraciones e IA (interfaz)

En **Calendarios → seleccionar una empresa → Integraciones e IA** (solo propietario):

- Elegir el calendario que se desea conectar.
- Crear una credencial de **solo lectura** o de **lectura y escritura** para un asistente. Cada token pertenece a **un calendario** de **una empresa**. El token aparece una sola vez y solo se almacena su hash SHA-256. Caduca a los 90 días como máximo y puede revocarse inmediatamente.
- Ver y revocar las credenciales de esa empresa.
- Descargar un ICS completo del calendario para el período seleccionado por la interfaz (30 días anteriores y 335 siguientes).
- Crear enlaces privados de suscripción ICS para aplicaciones externas. Son **solo lectura**, revocables y caducan en un máximo de 365 días. **Por defecto muestran «Ocupado» y las horas, no títulos, descripciones ni ubicaciones.** El propietario puede autorizar detalles al crearlos.

El botón no aparece para lectores ni editores; los endpoints también comprueban los permisos en el servidor.

### 2. API independiente para asistentes telefónicos

Un agente **no reutiliza cookies de navegador ni CSRF ni credenciales Odoo**. Envía su token en una cabecera `Authorization: Bearer <TOKEN>` exclusivamente a los endpoints `/api/v1/agent/*`. No se admite token en parámetros de URL.

| Método | Ruta | Función |
|---|---|---|
| `GET` | `/api/v1/agent/context` | Empresa, calendario, zona horaria, permisos y recursos (sin datos de Odoo) |
| `GET` | `/api/v1/agent/availability?start=…&end=…&resource_id=…` | Ocupación del calendario y, opcionalmente, del recurso entre todos los calendarios de su empresa |
| `GET` | `/api/v1/agent/slots?start=…&end=…&duration_minutes=60&step_minutes=30&resource_id=…` | Propuestas de huecos libres en UTC |
| `GET` | `/api/v1/agent/appointments?start=…&end=…` | Citas creadas desde agentes en ese calendario (no eventos manuales) |
| `GET` | `/api/v1/agent/appointments/{id}` | Detalle de cita de agente |
| `POST` | `/api/v1/agent/appointments` | Crear una cita con clave de idempotencia obligatoria |
| `PATCH` | `/api/v1/agent/appointments/{id}` | Modificar una cita creada por agentes |
| `POST` | `/api/v1/agent/appointments/{id}/cancel` | Cancelar una cita de agente |

Ejemplo de solicitud de disponibilidad (reemplazar dominio, token y fechas):

```bash
curl -H "Authorization: Bearer $CONTROL_AGENT_TOKEN" \
  'https://mi-plataforma.example/api/v1/agent/slots?start=2026-12-01T08%3A00%3A00Z&end=2026-12-01T17%3A00%3A00Z&duration_minutes=60&step_minutes=30'
```

Ejemplo de creación **después de recibir confirmación del cliente**:

```bash
curl -X POST 'https://mi-plataforma.example/api/v1/agent/appointments' \
  -H "Authorization: Bearer $CONTROL_AGENT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "title":"Visita de instalación",
    "start_at":"2026-12-01T10:00:00+01:00",
    "end_at":"2026-12-01T11:00:00+01:00",
    "status":"confirmed",
    "request_key":"llamada-123-visita-001"
  }'
```

El `request_key` debe mantenerse **idéntico** si la centralita reintenta la misma solicitud. Otra solicitud con la misma clave y datos diferentes devuelve `409`. La creación del evento, su asociación con el agente y su auditoría se guardan en **una transacción**. Las modificaciones y cancelaciones también generan auditoría dentro de la misma transacción.

Los agentes solo pueden leer los horarios ocupados de eventos humanos, **no sus títulos ni sus notas**. Una credencial de escritura puede modificar las citas registradas por cualquier agente **en su calendario**, pero **no** las creadas manualmente por humanos. Para conectar varios calendarios hay que crear varias credenciales.

Se aprovecha el mismo control de conflictos por calendario, horarios laborales y disponibilidad de recursos que utiliza la interfaz humana. El servicio impide dos reservas confirmadas simultáneas con un mismo recurso, incluso si los eventos están en calendarios distintos de la misma empresa (protección transaccional PostgreSQL).

Límites intencionados:

- **60 peticiones/minuto por token**, controladas en PostgreSQL con bloqueo de fila.
- Consultas de disponibilidad de **hasta 14 días**, con máximo 1.000 eventos por consulta.
- Máximo **50 huecos devueltos** en una consulta; paso de 15 a 120 minutos y duración de 15 a 480 minutos.
- Creación de citas únicamente en los **próximos 180 días**, con duración máxima de **8 horas** y clave de idempotencia de 8 a 60 caracteres.
- Máximo **10 credenciales activas por empresa**, con una validez de 1 a 90 días.
- Creación de citas sueltas; la gestión de series recurrentes sigue disponible en la interfaz humana, no en esta API de agentes.

### 3. ICS (primera interoperabilidad)

- **Descarga autenticada:** `GET /api/v1/calendars/{cid}/export.ics?start=<ISO8601>&end=<ISO8601>` (máximo 366 días y 2.000 eventos). Respeta los permisos habituales de la plataforma; incluye títulos y detalles.
- **Suscripciones privadas:** `POST /api/v1/calendars/{cid}/feeds` crea una URL `GET /api/v1/calendar-feeds/<secreto>.ics` apta para lectores externos, sin exigir inicio de sesión. Solo el propietario puede crear, listar y revocar suscripciones. Incluye los últimos 30 días y 365 días hacia delante, con máximo 2.000 eventos.
- Calendarios `.ics` con eventos individuales, UID estable, fechas UTC, caracteres Unicode escapados y líneas plegadas según el formato iCalendar.
- Las respuestas declaran `Cache-Control: no-store`. El feed privado utiliza `Referrer-Policy: no-referrer` y `X-Robots-Tag: noindex`.

**Seguridad de la URL ICS:** a diferencia de la URL normal de un calendario de la plataforma, el enlace privado de suscripción **sí actúa como una credencial de solo lectura**. Cualquiera que obtenga el enlace podría consultar su contenido hasta que caduque o se revoque. No lo publiques, redáctalo en los registros de proxy y evita compartirlo en mensajes públicos. Revocar un enlace no borra copias que un servicio externo ya haya descargado.

**No se ha implementado** CalDAV ni sincronización bidireccional con Google, Apple u Odoo. Cada proveedor externo decide cada cuánto actualiza su suscripción. Tampoco se ha incorporado todavía telefonía, transcripción, voz, verificación de identidad del interlocutor ni envío de SMS: son componentes del proyecto futuro de IA telefónica. La API recibe operaciones autorizadas, pero la confirmación verbal y el consentimiento del cliente deberán controlarse en el agente que la utilice.

## Estructura y actualización sin Alembic

Se incorporan tres tablas nuevas, sin alterar las ya existentes:

- `calendar_agent_credentials`: identidad, alcance, permiso, hash, caducidad, revocación y cuota.
- `calendar_agent_events`: vinculación de una cita creada por agente.
- `calendar_feed_credentials`: suscripciones ICS con hash de URL secreta, privacidad y expiración.

`Base.metadata.create_all()` crea estas tablas nuevas automáticamente en PostgreSQL al iniciar el backend; **no hay migraciones ni scripts destructivos**. Antes de sustituir el código, haz copia de seguridad, conserva `.env`, la configuración HTTPS, PostgreSQL y sus volúmenes. No cambies `ENCRYPTION_KEY` ni las claves VAPID/SMTP existentes.

```bash
docker compose up --build -d
```

### Comprobación recomendada

1. Entrar con el propietario de la empresa y abrir `Calendarios → Integraciones e IA`.
2. Crear un token **solo lectura** para un calendario y probar `GET /agent/context` y `GET /agent/slots`. Comprobar que `POST /agent/appointments` devuelve `403`.
3. Crear un token de escritura y reservar una cita nueva con `request_key`; repetir exactamente la misma solicitud. Debe regresar el mismo ID. Intentar un solapamiento con un recurso ocupado en otro calendario debe dar `409`.
4. Verificar que el agente **no** puede editar un evento humano. Revocar el token y comprobar que el siguiente intento devuelve `401`.
5. Exportar ICS, crear una suscripción sin detalles, añadirla a un calendario externo y comprobar que solo se ve la ocupación. Revocarla y comprobar que devuelve `404` (la actualización externa puede tardar).
6. Comprobar que paneles Odoo, notificaciones, PWA, vistas de calendario y accesos humanos siguen funcionando.

## Pruebas y límites de validación

- Las pruebas de backend se ejecutan con una base SQLite aislada; los bloqueos PostgreSQL y el proxy HTTPS requieren pruebas de integración reales.
- Las pruebas del frontend y el análisis sintáctico TSX pasan. No se ejecutó la compilación completa de Next.js, porque las dependencias no estaban disponibles en la caché del entorno de trabajo. El despliegue Docker realizará dicha compilación, pero debe validarse en pruebas antes de producción.
- La primera sincronización ICS depende del servicio externo; la suscripción es un feed leído periódicamente por terceros, no un enlace de edición.
