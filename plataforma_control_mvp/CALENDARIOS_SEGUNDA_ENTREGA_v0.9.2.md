# Calendarios propios — Segunda entrega v0.9.2

Base: v0.9.1 integrada sobre la última versión real de la plataforma. Se mantienen las funciones Odoo, Bloques A/B/C y correcciones globales de selectores.

## Incluido

- Franjas de media hora en las vistas semanal y diaria (08:00 a 20:00): pulsar para crear cita de una hora que comienza en esa franja.
- Reprogramación de una cita arrastrándola hasta una franja, y ajuste de inicio/fin mediante el formulario. El arrastre mueve una sola ocurrencia y conserva su duración.
- Personas, salas y recursos internos por empresa con horarios semanales editables, zona horaria propia y selección opcional en eventos.
- Comprobación de disponibilidad del recurso en todos los calendarios de la misma empresa; previene conflictos de horario, respeta jornada laboral e ignora eventos cancelados/no bloqueantes.
- API GET/POST/PATCH de recursos, y GET de disponibilidad de un recurso sin revelar títulos privados.
- Actualizar o eliminar ocurrencia individual, siguientes ocurrencias o serie completa de una repetición diaria/semanal.
- API existente mantiene compatibilidad de eventos sin recurso.

## Alcance y limitaciones

- No se integra Odoo ni proveedores externos. Las personas/recursos no son cuentas Odoo ni asignaciones automáticas de empleados.
- Las recurrencias continúan materializándose hasta un año y solo contemplan repetición diaria/semanal. No se incluye una regla RFC 5545 completa, excepciones de calendario ni festivos.
- Las franjas y edición de fechas usan hora local del dispositivo. El recurso aplica su zona horaria al comprobar la jornada; conviene verificarla al reservar desde otros husos horarios.
- El bloqueo de calendario ya existente sigue vigente además del bloqueo por recurso. Dos citas que bloquean el mismo calendario no pueden solaparse aunque asignen recursos diferentes.
- El arrastre se ofrece en dispositivos compatibles con HTML drag-and-drop; en móvil siempre está disponible el editor de fecha/hora.
- Los horarios de trabajo se aplican a nuevas reservas y cambios; cambiar un horario no reprograma eventos antiguos.
- En PostgreSQL se emplean bloqueos transaccionales para las reservas. No se ha ejecutado una prueba real de despliegue Postgres + Next.js en este entorno.
- Se incorporan dos tablas nuevas con create_all(); no se modifican las tablas anteriores ni se añade Alembic. El sistema necesita permiso para crear tablas al arrancar.

## Despliegue

1. Copia de seguridad de PostgreSQL y del código existente.
2. Mantener el `.env` propio, no copiar uno del ZIP.
3. Sustituir código y ejecutar `docker compose up --build -d`.
4. Crear una persona/recurso con horario 09:00–18:00 y probar en dos calendarios de la misma empresa una reserva solapada: la segunda debe dar error 409.
5. Probar edición de series (solo esta / siguientes / todas) y permisos de lector.

## Pruebas

Ejecutar `cd backend && PYTHONPATH=. pytest -q` y `cd frontend && npm test`.
