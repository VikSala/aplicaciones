# v0.4.5 — Cabecera compacta de Proyectos

Actualización visual sobre la v0.4.4.

- Cabecera como la referencia: **Proyectos** y **Ordenados por última actualización** a la izquierda.
- A la derecha aparecen solo **Todas las etapas** y **Exportar CSV**, sin etiqueta adicional ni contador de proyectos.
- Selector con nombre accesible para lectores de pantalla.
- En pantallas pequeñas los controles se reorganizan sin desbordar el panel.
- Sin cambios en indicadores, datos, conexiones, sincronizaciones, alertas ni base de datos.

## Actualización

Extraer este ZIP completo sobre la carpeta existente `plataforma_control_mvp`, manteniendo `.env` y los volúmenes. Desde esa carpeta ejecutar:

```bash
docker compose up --build -d
```

No hace falta resincronizar Odoo. No usar `docker compose down -v`.
