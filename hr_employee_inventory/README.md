# ÓPTIMA · Inventario desde el portal personal · Odoo 18 Community

## Contenido

`hr_employee_inventory` 18.0.1.0.0. Módulo independiente de Partes de trabajo.

Depende de `stock` y `hr_attendance_employee_portal` versión que incorpora tarjetas por departamentos y autenticación PIN por acción (>=18.0.1.0.6). No modifica los módulos existentes. No añade una aplicación nueva a la pantalla de inicio.

## Instalación

1. Realiza una copia de seguridad de la base de datos de pruebas.
2. Copia la carpeta `hr_employee_inventory` a la ruta de addons.
3. Reinicia Odoo, actualiza lista de aplicaciones e instala el módulo. Si no se puede actualizar la web, instala desde consola: `./odoo-bin -c /etc/odoo/odoo.conf -d BASE_DE_PRUEBAS -i hr_employee_inventory --stop-after-init` y vuelve a arrancar Odoo.
4. Ve a Ajustes → General → **Inventario del portal del empleado** y elige una **Ubicación base del inventario**. Puede ser, por ejemplo, `OSE/Stock Almacén`. Si solo hay un almacén y no has configurado el campo, se utiliza la ubicación stock de ese único almacén. Recomiendo configurarla expresamente.
5. Ve a Empleados → Departamentos; en la ficha de cada departamento autorizado, añade la tarjeta **Inventario**. Por ejemplo, Almacén y Comercial. **La tarjeta no se asigna automáticamente a ningún departamento.** «Fichar» permanece siempre disponible.
6. Si necesitas ubicaciones adicionales por producto, abre Inventario → Productos → producto → pestaña Inventario → **UBICACIONES DE ALMACÉN**. Si tiene varias variantes, configúralas en la ficha individual de la variante/SKU. Las ubicaciones se eligen de las existentes (`stock.location` internas); no se crean textos libres.
7. Recarga la URL personal existente del empleado, sin generar una nueva.

## Flujo móvil

- PIN del empleado → tarjeta Inventario (solo departamentos autorizados).
- Buscar mediante SKU → seleccionar producto → ubicación base o una ubicación autorizada para ese SKU → unidades positivas → Añadir producto.
- Añadir más productos; las líneas del mismo SKU + ubicación se consolidan automáticamente.
- Cancelar abandona sin modificar stock.
- Aceptar muestra un resumen/confirmación; solo «Confirmar stock» crea los movimientos.
- Tras confirmar aparece la referencia de la operación.

## Stock y trazabilidad

- Por línea se crea un movimiento de ajuste positivo desde la ubicación virtual de ajuste de inventario hacia la ubicación interna elegida. No se asigna `stock.quant.quantity` directamente. Se utiliza `stock.move._action_done()` de Odoo 18.
- Todo se realiza dentro de una transacción y savepoint: si falla una línea, el servidor deshace todos los movimientos del intento.
- Una operación dispone de un identificador persistente y bloqueo `FOR UPDATE`; reenviar su confirmación no vuelve a sumar stock.
- Los responsables de Inventario pueden consultar el historial en **Inventario → Operaciones → Incorporaciones del portal** y seguir los movimientos desde cada operación.
- Los productos con seguimiento por lote o serie se rechazan con un mensaje informativo en esta primera versión; requieren un flujo propio de captura de lotes/series.
- Máximo 50 líneas y 1.000.000 de unidades por línea. Se respeta la precisión de la unidad de medida.
- La edición de ubicaciones está reservada a gestores de Stock. No es necesario que el empleado disponga de usuario interno de Odoo.

## Pruebas recomendadas en servidor de pruebas

1. Empleado sin departamento → solo Fichar.
2. Almacén con tarjeta → Fichar e Inventario. Comercial sin tarjeta → solo Fichar. Añadir tarjeta a Comercial → aparece sin URL nueva.
3. PIN incorrecto, sesión caducada y acceso a RPC sin PIN → no deben poder sumar existencias.
4. Buscar SKU exacto y parcial; elegir una variante concreta y ver ubicaciones disponibles.
5. SKU con ubicaciones extra → comprobar base y extras. Intentar manipular ID de una ubicación no autorizada → se rechaza.
6. Añadir cantidades decimales válidas según la unidad de medida; rechazar cero, negativas y valores no permitidos.
7. Cancelar → cantidad sin cambios. Aceptar y confirmar → stock incrementado en la ubicación exacta.
8. Reenviar por segunda vez `confirm` con el mismo `operation_id` → el stock no se duplica.
9. Varios productos y ubicaciones → movimientos trazables; forzar un error en una línea → no queda actualización parcial.
10. Probar en móviles Android/iOS y validar barras inferiores y teclado.

## Límites de validación

Los archivos pasan verificaciones sintácticas Python, JavaScript y XML, pero aún deben probarse en una instalación real de Odoo 18 con PostgreSQL. Revisa también cómo se contabilizan los ajustes de inventario en tu configuración de valoración de stock.


## Corrección v18.0.1.0.1

Se ha corregido el `OwlError: Failed to compile template hr_attendance.public_kiosk_app / Unexpected token '{'`.
El evento Intro del buscador SKU se gestiona ahora desde el método JavaScript
`inventoryOnSkuKeydown`, sin incluir bloques JavaScript dentro de un atributo OWL.
No se han modificado los modelos, la lógica de stock ni los permisos.

Para actualizar: sustituir la carpeta, reiniciar Odoo, actualizar el módulo
`hr_employee_inventory` y recargar los recursos del navegador.
