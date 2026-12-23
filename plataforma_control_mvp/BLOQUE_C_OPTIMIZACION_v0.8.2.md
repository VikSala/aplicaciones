# Plataforma de Control v0.8.2 — Optimización del Bloque C

## Problema resuelto

La v0.8.1 consultaba la totalidad de cabeceras de `sale.order` y a continuación lotes de líneas de hasta 250 pedidos, causando sincronizaciones largas cuando Odoo tenía miles de pedidos históricos. El selector de canal no es una consulta: opera sobre los agregados del último snapshot.

## Cambios

- **Ventana móvil de 12 meses naturales:** `sale.order.date_order >= YYYY-MM-DD 00:00:00`, calculada en UTC cuando comienza cada extracción. Se consultan los IDs más recientes mediante `search(order="date_order desc, id desc", limit=5001)`; se leen como máximo 5.000 cabeceras. Se excluyen los pedidos anteriores, aunque se hayan modificado recientemente.
- **Control de cobertura:** si existen más de 5.000 pedidos durante el período, el snapshot indica `complete=false` y `orders_truncated=true`, y señala que el resultado representa solo los más recientes. No se presenta como una cifra total de todo el período.
- **Líneas con presupuesto estricto:** antes de descargar líneas se cuenta el conjunto acotado de `sale.order.line`. Si supera las 20.000, no se descargan; desaparecen rankings/unidades y se muestra aviso. Las métricas de cabecera (pedidos, valores de PV, ticket medio) permanecen disponibles como cifras del conjunto de pedidos analizado. Los filtros por producto/categoría requieren líneas completas, por lo que no se ofrecen cálculos incorrectos cuando falten.
- **Incremental real de cabeceras seleccionadas:** la caché privada de Bloque B se reutiliza por conexión, credenciales, usuario, compañía y filtros. Se concilian los IDs vigentes del conjunto reciente y se recuperan solo nuevos/modificados mediante `write_date` inclusivo. Las bajas, archivados y pedidos que caen fuera del tope dejan de contarse. La caché cambia de ámbito si cambia la fecha de corte.
- **Estabilidad de lotes de líneas:** la agrupación por bandas fijas de IDs impide que la incorporación de un nuevo pedido invalide indiscriminadamente todas las cachés de líneas.
- **Facturas contabilizadas:** se consultan solo las fechadas dentro de los mismos 12 meses y, si superan el límite máximo, se omiten los totales contables y se muestran como no disponibles (nunca como cero).
- **Productos:** se evita ampliar descontroladamente la consulta de metadatos de producto.
- **Comparativas temporales:** si el intervalo elegido empieza antes de la ventana disponible, se explica que queda fuera de cobertura; si solo la comparación anterior cae fuera, no se simula una comparación contra cero.
- **Interfaz:** fecha inicial, volumen de pedidos efectivamente incluidos, límites y posibles truncamientos visibles. Canales `Todos / Solo manuales / Solo eCommerce` aplicados a todos los indicadores de ventas.

## Configuración opcional (.env, conservar el existente)

```dotenv
ECOMMERCE_MONTHS=12
ECOMMERCE_MAX_ORDERS=5000
ECOMMERCE_MAX_LINES=20000
```

No es necesario añadirlas: esos son los valores predeterminados. La protección general `MAX_SYNC_RECORDS` puede imponer un tope menor. **No se añaden columnas, tablas nuevas, migraciones ni Alembic.** No se incluyen `.env`, bases de datos ni copias locales en el paquete.

## Despliegue

1. Realizar copia de seguridad de PostgreSQL y guardar el `.env` actual.
2. Sustituir el código por el contenido de este ZIP, sin borrar volúmenes.
3. Ejecutar `docker compose up --build -d`.
4. Sincronizar la tarjeta E-Commerce y comprobar el nuevo encabezado de período y cobertura.
5. Comprobar con Odoo que los pedidos del último año, importes y canales coinciden dentro de la ventana y los límites. Los snapshots históricos anteriores siguen en la base, sin reescribirse.

No ejecutar `docker compose down -v`.

## Pruebas

Backend: `PYTHONPATH=backend python -m pytest backend/tests -q`.
Frontend: `cd frontend && npm test`.

Los tests utilizan lectores simulados; el funcionamiento y rendimiento deben comprobarse en tu instancia real de Odoo 18. No se ha podido certificar aquí el tiempo de cada llamada XML-RPC ni ejecutar una compilación Next.js completa sin instalar sus dependencias de producción.
