# Bloque C — E-Commerce avanzado (v0.8.1)

## Alcance

Se parte de la versión 0.7.0. Se conservan íntegros los bloques A y B.
Sin Alembic, migraciones ni modificaciones de las tablas existentes.

**Filtro comercial único para toda la tarjeta**

- Selector inmediato: **Manuales + eCommerce**, **Solo manuales**, **Solo eCommerce**. Se aplica a KPIs, ticket medio, importes de pedidos, rankings de productos/categorías, evolución mensual, análisis por períodos, histórico por sincronizaciones y CSV. No es necesario volver a sincronizar para alternar entre canales.
- Las tarjetas existentes no se alteran. El selector consulta desgloses independientes almacenados en el último snapshot; los snapshots de versiones anteriores siguen válidos para el total, pero no se presentan como datos históricos de un canal concreto.
- Odoo 18: se identifica el origen con `website_id` si existe, o `is_ecommerce` como alternativa en instalaciones personalizadas. Si no existe ninguno, todos los pedidos consultables se consideran manuales (y se informa de ello).
- Los indicadores globales empiezan por **total de pedidos** y **pedidos confirmados**, para que una empresa sin tienda web tenga una vista inicial útil.

**Pedidos y catálogo (según el estado actual de Odoo)**

- Lectura de `sale.order` y `sale.order.line` para consultar unidades solicitadas en pedidos confirmados (`sale` o `done`), pedidos, importe sin impuestos y ticket medio de pedidos confirmados por divisa.
- Lectura de catálogos incluyendo productos y plantillas archivados que figuran en pedidos históricos. Extracción de líneas en lotes de como máximo 250 IDs de pedido para evitar peticiones XML-RPC desmesuradas.
- Ranking de hasta 10 productos y 10 categorías por cantidad de las líneas de pedidos confirmados; se incluyen nombres, cantidades y número de pedidos distintos. Las unidades de medida de líneas podrían diferir y NO se convierten automáticamente a una unidad común; el control lo advierte.
- Filtros persistentes de tarjeta `product_id` y `category_id`, combinables (AND). Un filtro de categoría incluye las subcategorías mediante `child_of`. La selección se realiza mediante búsquedas limitadas y autenticadas a Odoo.
- En tarjetas filtradas, el valor del pedido procede solo de las líneas seleccionadas, NO del importe completo del encabezado. Un pedido entra en el recuento cuando contiene al menos una línea que cumpla los filtros. Los pedidos completos sin filtros preservan el comportamiento histórico v0.7.0.
- Análisis temporal de pedidos por `date_order`, ahora incluyendo cantidad de líneas confirmadas, filtros web/manual y comparativa con periodo anterior o año anterior.
- Si el conector no puede consultar líneas o metadatos, el resumen informa de cobertura insuficiente. Para aplicar filtros de producto/categoría, los fallos de acceso o la lectura parcial impiden usar un resultado engañoso.

**Facturación y pagos (ámbito distinto de los pedidos)**

- Se consultan **todas las facturas de cliente contabilizadas de la compañía seleccionada** (`account.move`, `out_invoice` y `out_refund`, `state=posted`), de forma separada del volumen de pedidos. Los importes se presentan por moneda y se separan facturas y abonos; no se suman divisas distintas.
- El panel muestra recuento de facturas con `payment_state='paid'`, pero **no se presenta como importe cobrado ni como ingreso bancario verificado**.
- Los cobros reales NO se calculan: identificar importes cobrados requiere verificar conciliaciones/pagos y su naturaleza, no inferirlos a partir de `payment_state` ni del saldo residual.
- La facturación no se atribuye a canal web/manual ni a filtros de producto/categoría. Únicamente se muestra al seleccionar **Manuales + eCommerce**, con etiqueta explícita de **compañía completa**; las fechas corresponden a `invoice_date`. Esto evita presentar datos de toda la compañía como si fueran de un solo canal.
- Si Odoo deniega el acceso a `account.move` o se alcanza el límite de extracción, no se muestran falsos importes cero: se avisa de la falta de disponibilidad.

## Archivos principales

- `backend/app/metrics.py`: métricas de pedidos, líneas, productos, categorías e importes contables.
- `backend/app/odoo.py`: modelos de catálogo, restricciones por compañía y búsqueda Odoo limitada.
- `backend/app/main.py`: selector autenticado `GET /api/v1/odoo-connections/{cid}/ecommerce-options` con parámetros `model=products|categories`, `query`, `company_id` opcional; admite solo conexiones del usuario propietario.
- `backend/app/temporal.py`: unidades y facturación (siempre independiente) por intervalo.
- `frontend/app/page.tsx`: filtros editables de E-Commerce.
- `frontend/components/CommercePanel.tsx`: rankings y panel de facturación.
- `frontend/components/TemporalPanel.tsx`: unidades y facturación temporal.
- `frontend/app/globals.css`: diseño adaptativo.

## Instalación en producción

1. Haz copia de seguridad de PostgreSQL y de tu archivo `.env`.
2. Sustituye el código de la instalación v0.7.0 por el contenido del ZIP **sin sobrescribir tu `.env`**.
3. Ejecuta `docker compose up --build -d` con las variables de la instalación actual.
4. Abre una tarjeta E-Commerce, selecciona producto/categoría si corresponde y solicita sincronización. Las tarjetas existentes se mantienen, sin recrearlas.
5. Comprueba en Odoo que el usuario de integración puede leer `sale.order`, `sale.order.line`, `product.product`, `product.template`, `product.category` y, si se desea facturación, `account.move`.
6. Contrasta una selección de pedidos y facturas del mismo periodo con Odoo real, especialmente si hay varias compañías, divisas, abonos o catálogos de gran tamaño.

## Validaciones realizadas

- Backend: **79 pruebas automatizadas correctas** (incluidas 12 específicas de Bloque C).
- Frontend: **38 pruebas automatizadas correctas** (incluidas 4 específicas de Bloque C).
- Comprobada sintaxis TS/TSX de los archivos modificados mediante el parser de TypeScript.
- No se ha ejecutado `next build` completo por falta de dependencias npm instaladas en el entorno de verificación y sin acceso al registro npm.
- No hay pruebas de conectividad realizadas contra las instancias Odoo reales del usuario.

## Límites conocidos

- Los top 10 y los importes históricos son estados actuales agrupados por fecha comercial, **no** un historial de eventos de confirmación o de factura.
- Los totales pueden ser incompletos si se supera `MAX_SYNC_RECORDS`; se advierte en métricas y finanzas se marca como no disponible cuando es incompleta.
- Filtros por producto/categoría son de tarjeta y para cambiarlos se debe editar la tarjeta. Al cambiar el filtro se purgan sus snapshots anteriores, conforme al comportamiento del Bloque A, y se genera uno nuevo.
- No se asignan facturas ni cobros a productos concretos: esa imputación exigiría rastreo verificable de las líneas de factura, pagos y conciliaciones.

## Qué comprobar con pedidos exclusivamente manuales

1. Abre un control E-Commerce, sincroniza y selecciona **Solo manuales**.
2. Verifica contra Odoo los pedidos confirmados (`sale`/`done`), cancelados, unidades, importes sin impuestos y ticket medio.
3. Cambia a **Solo eCommerce**. Si todavía no existen pedidos web, los indicadores y rankings deben reflejar 0 o ausencia de datos; no deben reutilizar los manuales.
4. Cambia a **Manuales + eCommerce**. Comprueba que el total equivale a la suma de los dos canales.
5. Prueba un intervalo temporal y el CSV en cada canal; los datos del CSV deben corresponder únicamente al canal seleccionado.
6. Comprueba que **Facturación y estado de pago** aparece solo en la visión completa y no se imputa erróneamente a manuales o web.

**Nota:** sin acceso a tu Odoo real no se ha validado qué campos devuelve exactamente tu instancia ni que las cifras coincidan con su contabilidad. El despliegue en producción debe pasar por esta comprobación.
