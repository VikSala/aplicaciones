# Plataforma de Control v0.9.3 — Tercera entrega: móvil, PWA y notificaciones

## Alcance

Se parte **exactamente de la v0.9.2** (segunda entrega de Calendarios). Se mantienen empresas, permisos, agenda global, calendarios propios, eventos y recursos, sincronización incremental y paneles Odoo.

1. **PWA instalable** con manifiesto, iconos propios, registro de `sw.js` y modo de ventana independiente. En Chrome/Android se presenta instalación si el navegador permite el diálogo; en Safari/iOS se indica cómo usar *Compartir > Añadir a pantalla de inicio*.
2. **Interfaz móvil** más cómoda para calendario, barra de herramientas, agenda y ajustes de avisos. No se modifica el cálculo de disponibilidad de la v0.9.2.
3. **Avisos automáticos opcionales** por correo SMTP y Web Push para eventos con `reminder_minutes` configurado, o eventos tipo recordatorio (a su hora). Cada usuario de una empresa compartida puede activarlos independientemente; no se envía nada sin consentimiento.
4. **Suscripciones Push cifradas** con la clave de la plataforma (`ENCRYPTION_KEY`). Las suscripciones solo se permiten para una lista de proveedores HTTPS reconocidos; el servidor no acepta destinos arbitrarios. La API exige sesión válida y CSRF.
5. **Cola persistente de recordatorios** en PostgreSQL: clave de deduplicación por evento/versión/usuario/canal/dispositivo, reintentos limitados, estados, comprobación de cancelaciones y permisos antes de emitir. Un fallo tras la aceptación SMTP/WebPush puede originar *un segundo aviso* tras reintentar, como en toda entrega **at least once**.
6. **Privacidad offline**: el service worker solo almacena `offline.html` público; **no almacena respuestas API, sesiones, paneles ni datos de calendarios**. Las notificaciones push muestran un mensaje genérico, sin clientes ni títulos, y enlazan a una URL de calendario que sigue requiriendo autenticación.

## Configuración necesaria

Para instalar la PWA desde el móvil y permitir Web Push hace falta **HTTPS con certificado válido**; el navegador trata `localhost` como excepción de desarrollo. No se habilitan avisos automáticamente. Con SMTP y VAPID ausentes, los calendarios siguen funcionando.

**Correo**: reutiliza el SMTP seguro ya configurado para alertas (`SMTP_HOST`, `SMTP_FROM`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` o `SMTP_SSL`). En **Calendarios > Avisos y móvil**, cada usuario puede indicar su correo y activar el envío de recordatorios. La configuración existente de alertas Odoo permanece independiente.

**Push**: una sola vez, en una máquina con Python y `cryptography`, ejecutar:

```bash
python scripts/generate_vapid_keys.py
```

El comando imprime las variables `WEB_PUSH_VAPID_PRIVATE_KEY`, `WEB_PUSH_VAPID_PUBLIC_KEY` y `WEB_PUSH_VAPID_SUBJECT`. Copiar las dos claves a tu **`.env` de servidor**, **sin subirlas a repositorios ni compartirlas**. Cambiar `WEB_PUSH_VAPID_SUBJECT` por un correo real, por ejemplo `mailto:notificaciones@empresa.es`. Mantener las claves entre actualizaciones; si se rotan, los dispositivos deberán suscribirse de nuevo. Todas las variables están expuestas únicamente a API/worker en `docker-compose.yml` (no al frontend).

Lista de destinos Web Push permitidos por defecto: `fcm.googleapis.com`, `updates.push.services.mozilla.com`, `web.push.apple.com`. Solo amplía `WEB_PUSH_ALLOWED_HOSTS` si tu navegador utiliza otro proveedor de confianza conocido. El servidor necesita salida HTTPS a estos proveedores y salida SMTP para correo. Si se modifica `.env`, reconstruye/reinicia los servicios con la nueva configuración.

En el navegador, abre **Calendarios > Avisos y móvil**, instala la PWA cuando proceda, y activa los avisos por canal. El navegador debe conceder explícitamente permiso a las notificaciones (en iPhone/iPad, la PWA debe estar añadida a pantalla de inicio cuando la versión de iOS así lo requiera).

## Modelo de recordatorios

- Cada persona con acceso de lectura al calendario (propietario o miembro) puede recibir avisos **solo si lo activó**.
- Los avisos con antelación están limitados a **7 días**, conforme al intervalo admitido por `reminder_minutes`; un evento de tipo «Recordatorio» sin antelación programada se avisa a su hora.
- El worker busca vencimientos cada **30 segundos** y solo incorpora los **últimos 20 minutos** por defecto (`CALENDAR_REMINDER_GRACE_MINUTES`). No se reenvía de golpe un histórico de citas tras una parada prolongada. Se procesan hasta 5.000 eventos próximos por consulta para limitar costes; en empresas excepcionalmente grandes se necesitaría paginación por vencimientos.
- Se vuelven a comprobar los permisos, la vigencia del evento y las preferencias **antes de enviar**. La cola puede entregar como máximo hasta 30 minutos después de la hora prevista, y nunca tras el final del evento. Tres intentos máximos; reintentos aproximados de 1 y 5 minutos.
- Los estados de entregas finalizadas se conservan **90 días**. El histórico de auditoría del calendario es independiente.
- La entrega **no equivale a una garantía de lectura**: depende de la conectividad, SMTP, proveedor Push, permisos del navegador, ahorro de energía y restricciones del sistema operativo.

## Instalación desde v0.9.2

1. Haz un respaldo de PostgreSQL y conserva **`.env` y `ENCRYPTION_KEY`**.
2. Sustituye los archivos del proyecto por los de este ZIP, sin sobrescribir secretos ni volúmenes.
3. Ejecuta desde la carpeta con `docker-compose.yml`:

```bash
docker compose up --build -d
docker compose ps
```

4. Comprueba primero tus calendarios, recursos y paneles. Las **tres tablas nuevas** (`calendar_notification_preferences`, `calendar_push_subscriptions`, `calendar_reminder_deliveries`) se crean en el arranque con `Base.metadata.create_all`; no se modifican tablas anteriores, no hay Alembic ni migraciones.
5. Abre el sitio por HTTPS, comprueba el manifiesto, la instalación, el acceso móvil y la configuración de avisos. Añade una cita cercana con un recordatorio de 1–2 minutos para verificar la recepción real en un buzón/móvil de pruebas.
6. Al actualizar el service worker, cierra y vuelve a abrir la PWA si el navegador conserva algún activo anterior. No uses `docker compose down -v`.

## Comprobaciones y límites

- Pruebas: **102 backend y 50 frontend superadas**. Se comprobó sintaxis de TS/TSX y `sw.js`, así como la estructura y los archivos del ZIP.
- No se ha podido realizar la **compilación completa de Next.js, el arranque real de Docker ni el envío SMTP/Web Push a proveedores externos** desde este entorno; deben probarse en despliegue HTTPS.
- No hay sincronización bidireccional Google/Apple/Odoo, modo edición offline, geolocalización ni autenticación especial para agentes IA; siguen pendientes para el siguiente bloque.
- No se guarda ningún dato de agenda offline por razones de privacidad; la aplicación instalable necesita red para consultar y cambiar citas.
- Los proveedores móviles pueden limitar o retrasar las notificaciones incluso si el servidor las ha enviado; no son un mecanismo de garantía de disponibilidad.

**La v1.0.0 futura** podrá utilizar esta base para credenciales de agentes IA, reserva transaccional y enlaces de suscripción ICS, sin convertir el calendario propio en dependiente de servicios externos.
