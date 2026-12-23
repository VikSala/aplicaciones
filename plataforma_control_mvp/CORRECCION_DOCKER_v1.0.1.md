# Plataforma de Control v1.0.1 — Corrección de compilación Docker

## Problema observado en v1.0.0

Al ejecutar `docker compose up --build -d`, la instalación de paquetes de Python falla tanto para la imagen `api` como para la imagen `worker`. El resolvedor de `pip` reporta que `pywebpush==2.5.0` depende de `cryptography>=47.0.0`, mientras que la versión anterior fijaba `cryptography==44.0.3`. Esto bloquea el build de Docker y cancela los demás pasos concurrentes (como la instalación npm del frontend).

## Corrección

- `backend/requirements.txt`: `cryptography==50.0.2`, conservando `pywebpush==2.5.0`.
- Se añade una prueba de regresión para evitar reintroducir versiones incompatibles.
- Versiones de la aplicación actualizadas a `1.0.1` para distinguir la entrega corregida.
- Sin cambios funcionales en calendarios, notificaciones, Odoo ni API de IA; sin migraciones ni cambios de tablas.

## Actualización

1. Haz copia de seguridad del proyecto y de PostgreSQL.
2. Conserva tu `.env` original; no está incluido en el ZIP.
3. Sustituye el código por esta versión sin eliminar el volumen de PostgreSQL.
4. Ejecuta desde la carpeta que contiene `docker-compose.yml`:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

5. Si falla de nuevo, guarda el nuevo log completo de compilación; ese fallo no será necesariamente el mismo conflicto de dependencias.

## Validaciones y límites

La compatibilidad de versiones se contrastó con los requisitos de `pywebpush` y la publicación de `cryptography` en PyPI. Sin Docker ni red para descargar paquetes, no fue posible realizar una compilación real de las imágenes en el entorno de preparación.
