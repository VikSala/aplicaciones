# Cambios de la Fase 4 — v0.4.0

Continuación compatible con Fase 3 v0.3.1.

- Backend: dos tablas aditivas para preferencias y cola; cuatro endpoints privados; integración de transiciones de alertas y worker SMTP.
- Frontend: nueva configuración de correo de alertas y resumen diario/semanal en Mi cuenta, estado SMTP, correo de prueba e historial de entrega.
- Docker: variables opcionales SMTP; sin cambios destructivos y sin dependencia adicional externa.
- Seguridad: opt-in por usuario, SMTP solo con TLS, datos agregados, no revelar secretos ni fallos SMTP en detalle.
- Validación: pruebas backend y sintaxis TS/TSX. Build Next.js pendiente de comprobar en Docker si el entorno de entrega no dispone de las dependencias npm.

Consulta README.md para la actualización y las limitaciones.
