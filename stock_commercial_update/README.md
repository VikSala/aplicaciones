# Actualizar Información Comercial

**Odoo 18 Community · 18.0.1.0.6**

Instale `stock_commercial_update` solo en el servidor desde el que se inicia el proceso. La compañía activa conserva sus propios Excel y conexiones. En **Inventario → Configuración → Actualizar Información Comercial** puede pulsar **Actualizar** o programar una actualización diaria.

## Instalación y primera prueba

1. Descomprima la carpeta en una ruta de complementos de Odoo. El entorno de Python que ejecuta Odoo debe disponer de `openpyxl`. El módulo depende de `stock`, `product_brand` y `website_sale_stock`.
2. Reinicie Odoo, actualice la lista de aplicaciones y busque el nombre técnico sin el filtro de aplicaciones. Instale el módulo en una copia de pruebas. Compruebe que hay un trabajador de cron operativo y que Español de España está activo.
3. El responsable de Inventario puede cargar los libros y solicitar el proceso. Para editar las conexiones también se necesita acceso a Ajustes. Se respetan los permisos locales de quien solicita la ejecución y los permisos del usuario técnico de cada Odoo.
4. Use únicamente conexiones de prueba al validar una copia. Compruebe los campos personalizados y la imagen. Si el módulo de sincronización de Productos está activo, las escrituras locales pueden generar cambios pendientes para sus propios destinos. Revise su programación para evitar envíos reales o duplicados.
5. Cargue los cuatro libros de una misma campaña. Guarde la configuración. Pulse **Probar conexión** en las líneas remotas y después **Actualizar**. Las pruebas de conexión comprueban lecturas y campos, no efectúan escrituras.
6. La acción planificada procesa los lotes en segundo plano. Puede cerrar la ventana y volver a entrar o recargar para ver el estado. Los documentos y conexiones quedan bloqueados durante la ejecución. El cron comprueba cada minuto si hay una actualización programada y procesa los lotes pendientes.
7. Revise **Resultado** y descargue el último `Excel_Base.xlsx` completado. Si el proceso falla se conserva la descarga anterior. Para la siguiente actualización puede reemplazar únicamente el Excel que haya cambiado.

**Tanto el botón Actualizar como la programación diaria realizan escrituras reales.** Antes de usar bases reales, compruebe el resultado con una copia aislada de cada base y una copia de seguridad reciente. Las escrituras ya aceptadas por otro Odoo y los lotes confirmados no se deshacen al fallar un lote posterior. Si hay una incidencia de escritura, revise la referencia en destino antes de volver a ejecutar.

## Programación diaria

La programación está desactivada al instalar o actualizar. Para actualizar desde una versión anterior, sustituya la carpeta del módulo, reinicie Odoo y actualice el módulo en Aplicaciones sin desinstalarlo.

1. Abra **Inventario → Configuración → Actualizar Información Comercial** y revise los cuatro Excel y las conexiones guardadas.
2. En **Programación**, marque **Sincronizar automáticamente**. Se propone su usuario. Un administrador de Ajustes puede seleccionar otro responsable de Inventario de la compañía en **Ejecutar como**.
3. Indique la **Hora diaria** en formato HH:MM y guarde. La hora inicial es **03:00**. **Próxima ejecución** muestra la fecha en la zona horaria de quien consulta la pantalla.

Se usa la zona horaria de **Ejecutar como**, con Europe/Madrid si el usuario carece de zona configurada. Si el reloj se adelanta y la hora elegida no existe, se utiliza el primer minuto válido posterior. Si la hora se repite, se usa la primera ocurrencia.

Cada día se ejecuta el proceso de **Actualizar** con los últimos cuatro Excel guardados. Se vuelve a leer el stock aunque los Excel sigan siendo los mismos. El módulo prepara los cambios, actualiza OSE, comprueba el Stock Alicante guardado antes de copiarlo a los destinos y genera **Excel_Base.xlsx**. Si también programa Productos, deje tiempo para que termine primero la actualización comercial si desea incluir sus cambios.

El botón manual sigue disponible y conserva el horario diario. Si hay una ejecución en curso, la automática espera. Tras una parada de Odoo se recupera una sola ejecución vencida. Cambiar la hora después de un intento automático no provoca otro ese día. Ante una incidencia consulte **Resultado**. Se conserva el último informe completado y puede volver a pulsar **Actualizar** tras corregir el problema.

## Cuatro documentos de entrada

Los nombres de archivo pueden cambiar. Suba cada libro en su campo correspondiente. Use formato XLSX y guarde previamente los libros recalculados. El lector utiliza los valores almacenados por Excel y no ejecuta fórmulas ni macros. Conserve las referencias con ceros iniciales como texto.

| Campo | Hoja y cabeceras | Uso |
|---|---|---|
| Stock completo | Primera hoja, fila 3. SKU, Stock ES, Stock BG, Próx. Llegada BG | Existencias de Madrid y Bulgaria y próximas llegadas |
| Sets y rollos | Primera hoja, fila 1. SKU, MEDIDA | Conversión de cantidades |
| SKU Page | Primera hoja, fila 1. SKU | Lista inicial VS |
| Scraped | Hoja ES, fila 1. SKU, Categoría | Descatalogados y Nuevos Productos |

Las medidas `(10 METER ROLL)` y `(5 METER ROLL)` dividen entre 10 y 5 y truncan la fracción. `10PCS/SET` y `6PCS/SET` multiplican por 10 y 6. El resto queda sin conversión. Bulgaria no baja de cero. Las cantidades en blanco o con un guion se consideran cero. Las cantidades ilegibles y las filas con valores contradictorios para una misma referencia detienen la preparación.

## Conexiones

OSE es siempre el Odoo que ejecuta el proceso. Se leen sus existencias directamente y recibe la actualización completa. Se admite una única conexión opcional a Odoo 16 por compañía.

Al actualizar, las antiguas conexiones de tipo OSE externa se archivan deshabilitadas. Si existen varias líneas de Odoo 16 se conserva la habilitada con URL y se archivan las sobrantes. Si había varias habilitadas con URL, revise la línea restante antes de activar Odoo 16.

Las demás conexiones son opcionales. No debe indicar como destino la propia base desde la que se ejecuta el proceso.

| Función | Comportamiento |
|---|---|
| Odoo 16 · Solo lectura | Solo suma las referencias de OSE cuya variante y plantilla están activas y cuya cantidad a mano (`qty_available`) es mayor que cero. Propone la compañía 2. Puede deshabilitar la línea, omitirla o vaciar su URL. Si la consulta falla, el proceso se detiene antes de escribir. Una consulta correcta sin coincidencias válidas aporta cero y el proceso continúa con OSE. |
| Destino adicional | Añada una línea por cada Odoo que deba recibir las mismas cantidades, prefijos, mensajes e imágenes. Cada servidor necesita sus campos y permisos. Se actualizan referencias existentes. |

**Stock Alicante en los destinos.** Primero se completa la actualización de OSE. En el siguiente lote se lee el campo `x_almacen_local` guardado en OSE por referencia. Todos los destinos reciben la misma lectura. Si el valor guardado difiere del cálculo, se vuelven a preparar los cambios de los destinos antes de enviar nada. Si falla la lectura, se detiene el envío. El Excel y las reglas de prefijos y avisos mantienen el cálculo inicial de la campaña.

Una referencia sin correspondencia en OSE conserva su Stock Alicante en destino. Si existe en OSE con Stock Alicante cero, se transmite ese cero. Las existencias físicas de los destinos nunca se suman.

**Stock local por referencia = existencias de OSE + existencias de Odoo 16.** Cuando se omite Odoo 16, solo se usa OSE. Una referencia individual ausente en Odoo 16 aporta cero. La lectura de OSE se mantiene sin cambios. En Odoo 16 se descartan los productos archivados y las cantidades nulas, cero o negativas antes de detectar duplicados. Si quedan dos variantes activas con stock positivo para la misma referencia, se solicita revisión. La compañía remota 0 elige la principal del usuario técnico.

Indique URL base sin ruta, base de datos, login y contraseña. Se admite HTTP o HTTPS, IP, dominio o nombre de servicio Docker. HTTP transmite la contraseña y los datos sin cifrar. Use HTTPS o un túnel cifrado en Internet. Un cambio de URL, base o login requiere introducir la contraseña de nuevo. Vaciar la URL elimina la contraseña almacenada. Las credenciales se guardan en una tabla privada de la base de origen sin cifrado en reposo. Proteja la base y sus copias. El paquete no contiene credenciales del script.

## Aviso de falta de stock para la marca 2

Al final de cada actualización manual o diaria, OSE y cada destino revisan sus propias plantillas activas de la marca con ID **2** en esa base. Verifique que el ID corresponde a la marca deseada en cada Odoo. Se respetan la compañía, los permisos y las exclusiones por variantes incompatibles. Odoo 16 sigue siendo de solo lectura.

Se vuelven a leer las cantidades guardadas. Deben valer exactamente cero `qty_available`, `x_almacen_local`, `x_almacen1_custom` y `x_transit_stock_custom`. Si un campo comercial pertenece a las variantes, debe ser cero en todas las variantes activas. La regla solo escribe `out_of_stock_message` en español si está vacío (incluido el HTML vacío del editor) o contiene «Haga ya su pedido» sin distinguir mayúsculas. Se mantienen los mensajes de próxima llegada, los de descatalogado y otros textos personalizados que no cumplan ese criterio. El resumen indica cuántas plantillas recibieron el aviso.

## Qué se modifica

- Se usan `x_transit_stock_custom` para Madrid, `x_almacen1_custom` para Bulgaria y `x_almacen_local` para la suma. El módulo comprueba qué campos pertenecen a la plantilla o a la variante. Deben existir en los destinos. No crea campos manuales.
- Para productos activos V-Tac se conserva la regla de poner a cero Madrid y Bulgaria sin dato de sustitución. Stock Alicante en los destinos solo se cambia si existe la referencia en OSE. Es imprescindible un fichero completo de stock, no una lista parcial de cambios. Primero se validan los libros y se preparan todos los destinos. Se escribe el valor final sin un vaciado masivo previo.
- VS excluye descatalogados. VN excluye la lista inicial de SKU Page. Un descatalogado pasa a VZ si su stock local conocido es menor que 1, no hay stock positivo de Madrid ni de Bulgaria y no hay llegada prevista. Los demás permanecen en VD. Si una referencia recibe prefijos contradictorios, se omite el cambio de nombre.
- Se sustituyen las dos primeras letras del prefijo entre corchetes, conservando el resto. Se respetan los nombres con `**` o `VQ226` y los nombres que carecen del prefijo esperado. Las plantillas con variantes que requieren cambios incompatibles se omiten y se indican en el resumen.
- En nuevos VZ se desactiva la compra sin stock. Si no tienen `x_icono8`, se aplica el aviso del script, la nota interna, la visualización de disponibilidad y el umbral 100000. Se obtiene el binario de `ir.attachment` ID **433695** en origen para el icono y para la primera imagen de la galería. Las demás imágenes se desplazan una posición. Si ya hay una imagen llamada PRODUCTO DESCATALOGADO, no se duplica. Compruebe que el solicitante pueda leer el adjunto y que corresponda a la imagen esperada en esa base.
- La prioridad de avisos es Madrid con existencias, Bulgaria con existencias y después Próximamente si hay llegada prevista y stock local inferior a 1. Se corrigen la comprobación de la columna de llegada y el caso de Madrid a cero. No se retira automáticamente la imagen de un antiguo VZ.
- No se cambia la categoría interna, no se crean fichas de productos y no se realizan movimientos ni ajustes de existencias físicas. Las cantidades físicas se consultan en `qty_available`.
- El libro de salida contiene Madrid, Bulgaria, VS, Odoo, VD, VN, Resultado y Proximamente. Resultado incluye las cuatro columnas de novedades de referencias ausentes en OSE.

## Pruebas incluidas

Desde la carpeta del módulo ejecute `python tests/test_process.py`, `python tests/check_workflow.py`, `python tests/test_daily.py` y `python tests/check_schedule.py` fuera de Odoo. Las pruebas de integración de `tests/test_odoo.py` requieren una base Odoo 18 aislada. Las pruebas portátiles utilizan datos sintéticos.
