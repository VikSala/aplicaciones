# v0.4.4 — Limpieza de interfaz para uso diario

Parte de la versión completa v0.4.3 y **no altera el backend ni los datos sincronizados**.

## Cambios visibles

- Añadido un favicon ICO multirresolución de Plataforma de Control, registrado mediante `frontend/app/favicon.ico` (ruta automática `/favicon.ico` de Next.js).
- Quitado del encabezado de todas las tarjetas el texto con nombre del origen y compañía predeterminada.
- Eliminadas notas técnicas del usuario final: explicación de exportaciones, reglas/límites de interpretación, nota de fechas/`unit_amount` del análisis temporal, aclaración de distribución por etapas y detalles técnicos bajo la rentabilidad.
- Eliminada del panel de Instalaciones la tarjeta **Conflictos de imputación (referencias)**, incluso sobre snapshots antiguos; tampoco se ofrece como nueva regla de alertas. **Su dato técnico, reglas existentes e histórico se conservan** para no introducir pérdidas silenciosas ni cambiar la sincronización.
- Renombrado **Proyectos e imputaciones** a **Proyectos**.
- Botón **Exportar CSV** ubicado junto al filtro de etapas en Instalaciones, y junto al título del acumulado global en E-Commerce y Trabajo remoto.
- Eliminada la etiqueta `v0.4.2` y la mención a la fase de la pantalla de acceso.
- Retirado de la portada el aviso obsoleto que afirmaba que la rentabilidad no estaba disponible. En proyectos sigue consultándose mediante `get_panel_data()` bajo demanda.
- Simplificados varios mensajes de seguridad, avisos y correo para personas no técnicas.

## Avisos que se mantienen

No se ocultan los avisos sobre **datos incompletos**, errores de sincronización, falta de permisos o fallos de consultas, ya que son necesarios para interpretar la información correctamente. Los campos etiquetados como estimados o candidatos siguen distinguiéndose de cifras certificadas.

## Actualización desde v0.4.3

1. Guarda una copia de `.env` y de PostgreSQL.
2. Extrae este ZIP completo sobre la carpeta actual `plataforma_control_mvp`, sustituyendo los archivos correspondientes **sin anidar dos carpetas**. Conserva `.env`.
3. Desde el directorio que contiene `docker-compose.yml`, ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Vuelve a abrir la plataforma en el navegador. Si se conserva el icono antiguo por caché, prueba una pestaña privada y confirma que `http://localhost:3000/favicon.ico` responde con el icono.

No hay migración de PostgreSQL ni hace falta resincronizar Odoo. No ejecutes `docker compose down -v`.

## Comprobaciones de esta entrega

- `cd backend && python -m pytest -q`: **43 pruebas superadas**.
- `cd frontend && npm test`: **23 pruebas superadas** (18 anteriores + 5 nuevas de interfaz, favicon y controles).
- Analizador TypeScript: **8 TSX sin errores de sintaxis**.
- El build completo de Next.js y la ejecución de Docker siguen pendientes de comprobar en el equipo de instalación (no hay paquetes npm de Next.js ni Docker disponibles en este entorno).
