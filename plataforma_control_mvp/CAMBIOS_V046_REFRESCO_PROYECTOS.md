# v0.4.6 — Corrección del refresco de Proyectos

## Problema
En un control de Instalaciones, las actualizaciones automáticas o la sincronización manual provocaban la acumulación de tablas de Proyectos dentro de la misma tarjeta. El cambio a otra tarjeta ya desmontaba la vista anterior desde v0.4.2.

## Solución
- El panel de proyectos deja de identificarse en React únicamente por el ID del control: ahora se identifica por `ID del control + observed_at` de la instantánea obtenida de la API. React debe desmontar la tabla anterior y sustituirla por la del nuevo resultado, en vez de reconciliar el mismo componente entre instantáneas.
- Se aplica `memo` al componente de Instalaciones. El polling cada 12 segundos no remonta la tabla mientras `observed_at` no cambie.
- El filtro de etapas se conserva en `sessionStorage` separado por control; la anchura de la columna Proyecto sigue almacenada en `localStorage`.
- El arrastre de la columna cancela y limpia sus controladores de eventos al desmontar la tabla, para evitar listeners globales residuales durante un reemplazo.

No se altera la API, las consultas de Odoo, las cifras, la base de datos, las reglas de alerta ni las preferencias SMTP.

## Actualización desde v0.4.5
1. Haz una copia de seguridad y conserva tu `.env` y el volumen PostgreSQL.
2. Descomprime el ZIP sobre la carpeta actual `plataforma_control_mvp` (sin crear una segunda carpeta anidada).
3. Desde esa carpeta ejecuta `docker compose up --build -d`.
4. Abre una pestaña nueva en `http://localhost:3000` y entra en un control de Instalaciones.

Si el navegador conserva recursos antiguos, puedes forzar solo la reconstrucción del servicio frontend con:

```bash
docker compose build --no-cache web
docker compose up -d --force-recreate web
```

No uses `docker compose down -v`. **No hace falta volver a sincronizar Odoo para instalar**.

## Comprobación funcional
1. Abre una tarjeta de Instalaciones y verifica que existe una sola sección «Proyectos» y una sola tabla.
2. Filtra por una etapa y pulsa «Sincronizar»; espera a que termine y comprueba que sigue existiendo una única tabla y conserva el filtro.
3. Espera 1–2 minutos en la misma tarjeta para cubrir varias actualizaciones automáticas. No debe aparecer una nueva tabla por cada lectura.
4. Abre la ficha de un proyecto, comprueba la rentabilidad y cambia a E-Commerce y vuelve a Instalaciones.

## Pruebas
- Backend: 43 pruebas automatizadas superadas.
- Frontend: 29 pruebas Node superadas, 5 de regresión específicas para el refresco.
- TSX de los dos archivos modificados validado mediante transpile TypeScript.
- No se ha podido ejecutar el build completo de Next.js ni reproducir el escenario en el navegador conectado a tu cuenta; comprobarlo en la instalación real.
