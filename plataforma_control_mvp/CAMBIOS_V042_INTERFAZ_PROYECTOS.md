# Plataforma de Control 0.4.2 — corrección de interfaz y navegación

Base: Fase 4 v0.4.1. No hay migración de PostgreSQL ni cambios en consultas XML-RPC.

## Correcciones

1. **Tablas repetidas y restos al cambiar de control:** el contenido de cada tarjeta está aislado en un elemento React con clave por ID. Al cambiar de tarjeta se desmonta por completo el panel anterior, incluida la tabla de proyectos. El sondeo periódico (cada 12 segundos) preserva la referencia de métricas cuando `observed_at` no cambia y rechaza respuestas antiguas. Los sondeos de una tarjeta/sesión abandonada se invalidan para evitar que afecten al estado actual.
2. **Ficha de proyecto:** ahora se renderiza en un portal a `document.body`, fuera de la tabla, evitando que quede recortada o afectada por contenedores desplazables. Se abre pulsando sobre el nombre del proyecto y se cierra con «Cerrar», la X, Escape o pulsando fuera.
3. **Acceso directo a Odoo:** junto al nombre de cada proyecto aparece un icono de enlace. Es un enlace HTML real que abre el proyecto de Odoo en una pestaña nueva sin depender de que se abra la ficha emergente. El botón «Ver tablero en Odoo» también se mantiene dentro de la ficha.
4. Se conservan las traducciones de etapas, ordenación por `write_date`, filtro y exportación de la v0.4.1.

## Qué verificar al instalar

- En una tarjeta de Instalaciones, abre la ficha al pulsar el nombre y prueba el icono directo a Odoo en otro proyecto.
- Cambia a E-Commerce y Trabajo remoto: no debe permanecer ninguna tabla de Instalaciones en la vista.
- Regresa a Instalaciones, sincroniza y espera varios ciclos de actualización (al menos 40 segundos). La tabla debe aparecer **una sola vez**.
- Si Odoo abre la pantalla de login, es normal si la sesión Odoo no está iniciada en esa pestaña.

## Actualización segura

1. Guarda copia de `.env` y una copia de seguridad de PostgreSQL antes de cambiar la versión.
2. Sustituye los archivos del proyecto por los de este ZIP sin borrar `.env` ni el volumen Docker.
3. Desde `plataforma_control_mvp` ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Cierra la pestaña anterior y abre la plataforma de nuevo para usar el frontend recién desplegado. No hace falta resincronizar Odoo, recrear controles ni vaciar PostgreSQL.
5. Si aún sirviera la versión vieja: `docker compose build --no-cache web && docker compose up -d --force-recreate web`.

No ejecutar `docker compose down -v` (destruye el volumen de PostgreSQL).

## Pruebas

- `cd backend && python -m pytest -q`: 38 pruebas superadas.
- `cd frontend && npm test`: 15 pruebas superadas, incluidas 5 pruebas nuevas para estabilidad del sondeo, separación por tarjeta, portal y enlace directo.
- Validación sintáctica TypeScript/TSX del código modificado: sin errores.

**Limitación:** no se ha podido compilar Next.js completo ni reproducir la interfaz en un navegador con el proyecto real porque el entorno no tiene acceso al registro npm. Verificar el comportamiento interactivo en el despliegue Docker.
