# Fase 3 · Corrección v0.3.1

Sobre v0.3.0. Corrige persistencia visual de respuestas temporales desactualizadas y reordena **Global → Análisis temporal → Alertas**.

- `frontend/components/TemporalPanel.tsx`: estado vinculado al identificador de solicitud y descartado inmediatamente al cambiar control, fecha, comparación, canal o snapshot; cancela solicitudes anteriores.
- `frontend/lib/temporalIdentity.ts`: helpers puros para identidad de petición y descarte de respuestas antiguas.
- `frontend/app/page.tsx`: sección temporal reubicada tras las métricas globales y antes de las alertas; panel con `key` por control.
- `frontend/tests/temporal_identity.test.cjs`: pruebas de filtrado de respuestas antiguas y orden de componentes.
- Sin cambios en esquemas, datos, ACL ni consultas XML-RPC.

---

# Fase 3 · Registro de entrega · v0.3.0

Base: v0.2.0; no reemplaza los datos ni las conexiones Odoo existentes.

## Funcionalidades

- Reglas de alerta por tarjeta: métrica autorizada, operador, umbral e importancia.
- Evaluación del worker al terminar una sincronización completa y al añadir una regla con snapshot existente.
- Apertura, deduplicación, reconocimiento y resolución automática de eventos; historial por tarjeta.
- Centro de avisos privado por usuario, con acceso al control afectado.
- CSV UTF-8-BOM y separador `;` de agregados diarios E-Commerce/Trabajo remoto o proyectos activos de Instalaciones.
- Conservación de la regla `is_ecommerce` y el filtrado de proyectos archivados.

## Archivos destacados

- `backend/app/alerts.py`: motor de reglas y transiciones.
- `backend/app/export.py`: exportación de agregados, neutralización de fórmulas CSV.
- `backend/app/models.py`: tablas `alert_rules`, `alert_events`.
- `backend/app/main.py`: API de alertas, bandeja global y exportación.
- `backend/app/worker.py`: evalúa alertas tras extraer cada tarjeta.
- `frontend/components/AlertPanel.tsx`: configuración y eventos de tarjeta.
- `frontend/components/AlertInbox.tsx`: bandeja personal.
- `frontend/app/page.tsx`: navegación e integración.
- `backend/tests/test_alerts_export.py`: comprobaciones de ciclo de vida, permisos, privacidad y worker.

## Verificaciones realizadas

- `PYTHONPATH=. pytest -q`: **24 passed**.
- Transpilación TypeScript de sintaxis TSX/TS modificados: sin diagnósticos sintácticos.
- Evolución aditiva simulada de SQLite: las cuentas existentes se preservan al añadir tablas.
- **Pendiente**: `npm run build` y despliegue Docker (el entorno de construcción no dispone de npm registry ni Docker).

## Límites

- Sin emails ni notificaciones push; los avisos se muestran en la aplicación.
- Las alertas son configurables y no se emiten hasta que existan reglas.
- No se calcula rentabilidad, no se mezclan monedas y no se reconstruye el historial pasado de cambios de etapa.
- Los CSV exportan el último snapshot, no el rango visual de fechas seleccionado.
- Las contraseñas de Odoo siguen cifradas y nunca se exportan.
