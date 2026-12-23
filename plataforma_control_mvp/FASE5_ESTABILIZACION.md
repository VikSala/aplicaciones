# Fase 5 — Estabilización y preparación de producción (v0.5.0)

> Alcance: fase 5 de **la secuencia de entregas del MVP actual**, no la fase 5 de la hoja de ruta original de 10 fases. Esta entrega **no** completa las funcionalidades 5–9 del plan original.

## Mejoras aplicadas

1. **Recuperación tras interrupción del worker**: jobs `running` cuyo `started_at` supera `SYNC_STALE_SECONDS` (por defecto, 1.800 s) pasan a `error` con código `worker_interrupted`. Al seguir activo el worker, se programará otra sincronización cuando finalice el intervalo de espera. El botón manual `Sincronizar` sigue disponible para reintentar inmediatamente. No se pierden los snapshots anteriores.
2. **Reintentos controlados**: si falla una lectura de Odoo, ya no se programan consultas automáticas cada cinco segundos. Se respeta `SYNC_INTERVAL_SECONDS` (900 s por defecto) desde el último intento fallido. Los errores siguen siendo visibles por tarjeta.
3. **Base de datos y contraseñas**: Docker ahora pasa `DB_HOST`, `DB_USER`, `DB_PASSWORD`, etc., al backend y SQLAlchemy construye la URL escapando correctamente caracteres como `@`, `:`, `/`, `%` o `#`. La variable `DATABASE_URL` continúa disponible para instalaciones externas no basadas en este Compose. El volumen PostgreSQL **no cambia**.
4. **Comprobaciones de salud**: `/api/v1/health` comprueba vida de API; `/api/v1/ready` comprueba también PostgreSQL (HTTP 503 si falla). Docker marca como saludables API, worker (latido local) y Next.js. `web` espera a API saludable. Los estados ayudan a identificar problemas desde `docker compose ps`, pero **no sustituyen la observación de los tres Odoo y SMTP reales**.
5. **Cabeceras defensivas**: `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` y `Permissions-Policy` restrictiva. Las respuestas API se sirven con `Cache-Control: no-store`.
6. **Operación**: `scripts/backup.sh`, `scripts/restore.sh`, `scripts/check_config.py` y `scripts/smoke_test.sh` para respaldo, restauración supervisada, evaluación local de configuración y verificaciones mínimas. Directorio `backups/` ignorado por Git.
7. **HTTPS opcional**: `docker-compose.https.yml` y `Caddyfile` para dominio real y TLS automático. Sin exponer API ni PostgreSQL al exterior; el frontend de Compose continúa vinculado a `127.0.0.1:3000` para uso local.

## Actualizar desde v0.4.6

**Paso 1: respaldo (antes de sustituir archivos).** Dentro de la instalación anterior y con Docker activo:

```bash
bash scripts/backup.sh
```

Si aún no tienes ese script, usa el comando equivalente en la **instalación actual**:

```bash
mkdir -p backups
docker compose exec -T db pg_dump -U control -d control -Fc > backups/antes_fase5.dump
```

Comprueba que el archivo no esté vacío. Haz otra copia segura de `.env`, especialmente de `ENCRYPTION_KEY` y `POSTGRES_PASSWORD`; ambos deben conservarse para acceder a la información y descifrar conexiones Odoo. No publiques el respaldo ni `.env`.

**Paso 2: código.** Extrae el ZIP de Fase 5 sobre `plataforma_control_mvp`, sin crear una carpeta anidada y sin reemplazar el `.env` existente. El ZIP no incluye `.env` ni PostgreSQL. **No ejecutes `docker compose down -v`.**

**Paso 3: comprobación y despliegue local** desde Git Bash:

```bash
python scripts/check_config.py
docker compose up --build -d
docker compose ps
bash scripts/smoke_test.sh
```

Los contenedores deben mostrarse `healthy` tras completar sus periodos de inicio. Si algún servicio falla:

```bash
docker compose logs --tail=100 api worker web db
```

No hagas `docker compose exec api python -m app.create_user` si ya tienes usuarios. Tampoco hace falta volver a crear controles ni sincronizar solo por esta actualización.

## Verificación funcional tras actualizar

- **Acceso y seguridad**: iniciar sesión con cuenta existente, cerrar sesión y comprobar que no se ven controles de otra cuenta. Crear una conexión solo cuando haya un usuario autorizado y comprobar que sigue respetándose la lista de hosts permitidos.
- **Instalaciones**: entrar en la tarjeta, esperar varios ciclos de refresco y confirmar que aparece **una sola tabla de Proyectos**. Sincronizar dos veces, comprobar orden por última actualización, filtrado por etapas y apertura de la ficha. Abrir el proyecto **616** y comparar la rentabilidad consultada bajo demanda con su tablero oficial Odoo. Este último punto requiere acceso real, no se prueba con los tests simulados.
- **E-Commerce**: comprobar pedidos confirmados/cancelados, valor por moneda, filtros de canal, períodos y exportación CSV. Comparar una muestra con Odoo.
- **Trabajo remoto**: contrastar tareas, partes de horas y períodos; no interpretar horas candidatas como productividad.
- **Alertas y correo**: provocar una alerta de prueba con un umbral elegido; comprobar un solo evento activo, reconocimiento y resolución. Si SMTP está configurado, enviar un correo de prueba y comprobar el historial de envíos y el destinatario correcto.
- **Persistencia**: reiniciar los servicios (`docker compose restart`) y comprobar que siguen presentes cuentas, tarjetas, conexiones, reglas y datos históricos. Probar restauración **en una instalación desechable**, no por primera vez en producción.
- **Responsive**: escritorio y móvil, cambio rápido entre tarjetas, sesiones y ausencia de duplicación de tablas.

## Copia y recuperación

```bash
bash scripts/backup.sh
```

Guarda una segunda copia cifrada fuera del equipo. Debes respaldar **tanto el archivo de datos** como el `.env` actual. El directorio `backups/` se queda en la carpeta del proyecto y no está cifrado automáticamente.

La restauración es **destructiva** y únicamente debe ejecutarse tras confirmar la versión y disponer de respaldo probado:

```bash
CONFIRM_RESTORE=RESTAURAR bash scripts/restore.sh backups/plataforma_control_FECHA.dump
```

El script valida el formato, detiene `api`, `worker` y `web`, restaura PostgreSQL y vuelve a iniciar los servicios. **Se reemplazan los datos actuales**; valida este proceso en un entorno de prueba antes de usarlo en producción. Mantén la clave original `ENCRYPTION_KEY`.

## Producción HTTPS (opcional)

Se requiere un dominio dedicado controlado por la empresa, DNS apuntando a la máquina y puertos TCP 80/443 disponibles (y UDP 443 opcional). En `.env` existente añade:

```dotenv
CONTROL_DOMAIN=control.empresa.es
SESSION_COOKIE_SECURE=true
```

No modifiques los demás secretos. Comprueba configuración y arranca el perfil HTTPS:

```bash
python scripts/check_config.py --production
docker compose -f docker-compose.yml -f docker-compose.https.yml up --build -d
```

Caddy termina HTTPS y reenvía al frontend por la red interna. Tras activar `SESSION_COOKIE_SECURE=true`, accede por **https://CONTROL_DOMAIN**: las cookies de sesión ya no funcionarán desde `http://localhost:3000`. No actives este perfil si ya tienes otro proxy/servidor web usando 80/443; en ese caso se debe integrar el proxy existente. Protege el acceso (firewall/VPN y contraseñas robustas), especialmente si se han permitido contraseñas cortas de forma voluntaria.

## Qué se ha probado y qué no

- Tests unitarios e integraciones API/worker con **PostgreSQL simulado en SQLite**: ver resultado de `pytest` incluido en la entrega. Comprueban salud, recuperación, cadencia, URL de PostgreSQL, permisos existentes, reglas y correos simulados.
- Tests Node sobre la lógica y estructura del frontend y comprobación de sintaxis de los archivos JavaScript/TypeScript disponibles.
- Comprobación de formato YAML y sintaxis de los scripts shell.
- **Pendiente en el entorno real**: build completo de Next.js dentro de Docker, arranque de PostgreSQL real, interacción real de navegador y los tres Odoo, rentabilidad `get_panel_data()`, entrega SMTP externa, Caddy TLS y restauración efectiva de una copia de seguridad.

Por tanto, esta entrega queda **implementada y comprobada de forma automatizada en lo disponible**, pero no debe declararse «puesta en producción validada» hasta superar la lista manual anterior.

## Alcance pendiente del plan original 0–9

Quedan fuera de esta fase, y deberán evaluarse más adelante: Alembic, conexión Odoo 19 vía JSON-2, filtros y edición/duplicación de tarjetas más amplios, motor compartido de sincronización incremental e históricos de cambio de estados, y KPIs específicos todavía no validados. La rentabilidad de proyectos se consulta oficialmente en Odoo bajo demanda; eso **no** resuelve automáticamente todas las reglas de progreso físico de las obras ni las desviaciones presupuestarias previstas inicialmente.
