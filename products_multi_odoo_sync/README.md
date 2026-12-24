# Actualizar Odoos: Productos

**18.0.1.0.19 · Odoo 18 Community · LGPL-3**

Envía el catálogo desde la compañía activa del Odoo de origen a una o varias bases mediante XML-RPC. Se instala solo en el origen y funciona de manera independiente del módulo de Contactos. Los destinos no necesitan un complemento receptor. Se comparan los datos en memoria sin generar libros Excel ni depender de un ordenador local.

## Coincidencias en español

Active **Español (España)** en ambas bases. Para las búsquedas por nombre, la sincronización manual y diaria y la vinculación manual usan `es_ES`. Se aplica a la comprobación de plantillas sin referencia, las categorías internas y públicas, las marcas, las etiquetas, las unidades y sus categorías, los atributos y valores de variantes, los proveedores, las monedas y los títulos de galería. Las referencias y los NIF se siguen comprobando como antes.

## Asistente de sincronización

1. **Solo el producto abierto** aparece seleccionado al abrir el asistente. Desde una lista, seleccione una única fila para el envío individual.
2. **Todos los cambios pendientes** procesa los cambios registrados para los destinos marcados. Solo en este caso se muestra **Procesar eliminaciones**.

**Sincronizar** pone en cola un envío real a los destinos seleccionados. Las operaciones retiradas que figuran en el historial no se pueden reintentar. Se omiten los lotes aún en cola de esas operaciones sin consumir pendientes. Los reintentos de envíos vigentes conservan su alcance original.

## Programación diaria

En Ajustes active **Sincronizar automáticamente**, elija **Ejecutar como**, indique la **Hora diaria** en formato HH:MM y guarde. Cada módulo tiene su propio horario por compañía. La hora inicial es **03:00**. Al actualizar, las programaciones activas siguen activas con esa hora inicial. Revísela antes de la primera ejecución.

Se usa la zona horaria del usuario elegido y, si falta, Europe/Madrid. Odoo muestra **Próxima ejecución** en la zona horaria de quien consulta el formulario. La hora local se mantiene al cambiar de horario. Si la hora no existe ese día, se usa el primer minuto válido posterior. Si se repite, se usa la primera ocurrencia.

Se procesan **Todos los cambios pendientes** de los destinos habilitados, con el filtro de autores y las bajas vinculadas. Cada comprobación diaria deja un registro en el historial, incluso sin cambios. Los envíos manuales no modifican el horario. Cambiar la hora después de un envío automático no produce un segundo envío automático ese mismo día.

La columna **Automática** identifica las ejecuciones diarias. **Resultado** muestra los cambios aplicados y las omisiones, o indica **Sin cambios pendientes**. Si todos los eventos quedan fuera del filtro de autores, el historial lo especifica y los eventos se conservan. Una comprobación sin cambios no contacta con los destinos ni modifica su fecha de último envío correcto. Si no hay destinos habilitados o el usuario está inactivo, se registra una incidencia.

El historial conserva el límite de siete ejecuciones terminadas por compañía entre manuales y automáticas. Los envíos automáticos figuran a nombre de **Ejecutar como**. Los administradores de Ajustes pueden consultar los de sus compañías autorizadas. El nuevo registro se aplica desde la actualización y no reconstruye comprobaciones anteriores.

El cron comprueba la cola cada minuto. Si hay otro envío en curso, espera a que termine. Si el servidor estuvo apagado, al volver se procesa una sola vez lo pendiente y se retoma la hora habitual al día siguiente.

## Destinos remotos por HTTP y HTTPS

La URL admite un dominio, una IP o el nombre del servicio de Docker y un puerto opcional. Se admite una barra final. Por ejemplo, `http://192.168.1.20:8069/` se guarda como `http://192.168.1.20:8069`. Indique la base, el usuario y la contraseña en sus propios campos. Omita rutas como `/web` y `/xmlrpc/2`.

Se utiliza el protocolo indicado tanto para autenticar como para sincronizar. HTTPS verifica el certificado y nunca cambia a HTTP en caso de error. **HTTP transmite la contraseña y los datos sin cifrar.** Utilice HTTPS o un túnel privado cifrado si el tráfico pasa por Internet. Guarde la conexión y los ajustes y pulse **Probar conexión** desde el origen.

## Si se ha eliminado el producto en destino

Una eliminación manual en destino deja el vínculo en origen. Para volver a dar de alta esa referencia, abra el producto original, seleccione **Solo el producto abierto** y marque únicamente el destino afectado. Pulse **Sincronizar** y compruebe el ID nuevo y las tarifas en destino.

El módulo comprueba el ID por lectura directa, la disponibilidad de las referencias (incluidas las archivadas) y la coincidencia con las referencias guardadas. Si hay un conflicto de identidad o una lectura incierta, se detiene. Las ejecuciones automáticas y de cambios pendientes mantienen la incidencia para evitar altas involuntarias.

Tras verificar el alta real se actualizan el ID y la fecha y se descartan las asociaciones de tarifas e imágenes de la ficha eliminada. El producto recibe las tarifas correspondientes a un alta nueva. Un precio local perdido con la ficha anterior no se recupera. No es necesario borrar vínculos ni modificar la base de datos a mano.

## Dominio excluido de la tarifa adicional de Óptima

En **Inventario → Sincronización de productos → Ajustes**, el campo **Dominio sin tarifa adicional de Óptima** se aplica a todos los destinos de la compañía activa. Su valor inicial es `b2b.optimaluz.com`. Sustituya ese valor y guarde los ajustes si cambia el dominio.

En cada alta se compara el dominio exacto de la URL del destino. Se ignoran el protocolo, las mayúsculas, el puerto y la barra final. Con el ajuste inicial, `https://b2b.optimaluz.com:443/` queda excluido. En otros destinos, incluidos `http://localhost:8070` y `http://localhost:8073`, se añade la línea de Óptima aunque el origen tenga otra URL. Los subdominios cuentan como destinos diferentes.

La regla sustituye al selector de cada destino. Revise el dominio antes de reanudar las altas si había desactivado la tarifa en algún destino. El cambio no completa productos anteriores ni elimina líneas existentes. Las operaciones puntuales retiradas se conservan en el historial y se omiten si seguían en cola.

## Diagnóstico de altas y actualizaciones · 18.0.1.0.9

Actualice solo Productos en el Odoo de origen. Sustituya la carpeta del módulo, reinicie Odoo y pulse **Actualizar** en Aplicaciones. Conserve la instalación y sus vínculos. La versión mantiene los ajustes de tarifas y la gestión del precio local de Óptima.

### Cómo comprobar una incidencia

1. Revise en destino si la referencia ya existe. Si la operación anterior llegó a crear la plantilla, puede faltar una variante, una tarifa o el vínculo local. No cree la ficha a mano sin revisar la referencia.
2. En origen abra el producto, seleccione **Solo el producto abierto** y marque únicamente el destino de prueba.
3. Pulse **Sincronizar**. Revise el resultado en Inventario → Sincronización de productos → Historial → Detalle de operaciones e incidencias.

### Qué indica el detalle

- **Campo** indica la ruta técnica del dato que falló al leer, comparar o preparar el envío. En las relaciones, los índices entre corchetes cuentan desde cero.
- **Campo indicado por Odoo** recoge un identificador técnico que el servidor señaló en su respuesta.
- **Campo de la operación** identifica el único campo solicitado o enviado. Una automatización del destino también puede provocar la incidencia.
- **Campo sin identificar** indica que faltan pruebas para atribuir el fallo a un dato concreto. Se enumeran los campos de esa operación. El detalle de un fallo local puede incluir el archivo, la función y la línea del módulo.
- Cuando el destino confirma el alta antes de una incidencia posterior, el informe indica el ID devuelto para facilitar la revisión. Si se interrumpe la conexión antes de la respuesta, compruebe el estado de la ficha antes del reintento.

Los textos HTML se convierten en texto compatible con XML-RPC conservando sus etiquetas. Los permisos de escritura, las restricciones, los cálculos y las automatizaciones del destino solo se comprueban al escribir. El historial limita cada detalle a 4.000 caracteres y evita copiar las respuestas de error completas del servidor.

## Tarifa de Óptima en productos nuevos

Actualice únicamente Productos en el Odoo de origen. Sustituya la carpeta, reinicie Odoo y pulse **Actualizar** en Aplicaciones sin desinstalar el módulo.

### Configuración de las tarifas

1. Abra Inventario → Sincronización de productos → Ajustes y seleccione el destino.
2. **Tarifas de proveedores** y **Proveedores excluidos** controlan solo las líneas copiadas de origen. La línea adicional de Óptima se configura por separado. Excluir las tarifas de origen de Óptima permite crear su línea local a cero incluso si en origen hay una tarifa con otro precio.
3. Guarde la conexión y los ajustes. En cada destino que reciba la línea adicional debe existir un único contacto principal activo llamado **Óptima Soluciones Eficientes, S.L.**, compartido o de la compañía seleccionada. También se admite el nombre sin el último punto. Si falta o hay varias coincidencias, el historial informa de la incidencia antes de crear la plantilla.
4. Pulse **Probar conexión**. El resultado indica si el dominio queda excluido o muestra el ID del proveedor en destino.

### Resultado en Compra

Tras copiar las tarifas normales, el módulo añade una línea para Óptima con el nombre del producto en el idioma configurado, la referencia interna, cantidad mínima 1 y precio inicial 0 en la moneda de la compañía de destino. Una plantilla con varias variantes recibe una línea por referencia, vinculada a su variante.

Una tarifa equivalente de Óptima sin fechas, con mínimo 1 y aplicable a la referencia, se conserva con su precio. Los tramos de otras cantidades y las tarifas temporales siguen su curso normal. La línea protegida se gestiona en destino y queda fuera de las modificaciones y retiradas automáticas de tarifas de origen. Si se elimina manualmente tras el alta completa, las actualizaciones ordinarias no vuelven a generar la línea inicial. La protección depende de conservar el vínculo de la plantilla.

El alta automática solo se ejecuta al crear la plantilla. Si la creación de una tarifa queda pendiente, el reintento comprueba qué referencias faltan antes de completar el alta.

### Comprobación

Envíe primero una referencia que aún no exista en la base de pruebas de destino. Revise en el historial la nota de tarifa inicial o de tarifa existente. En un alta real de prueba compruebe la pestaña **Compra**, edite allí el precio de Óptima y repita la sincronización. Verifique que el importe local sigue intacto y que el número de líneas no ha aumentado.

## Coincidencias por nombre o NIF · 18.0.1.0.7

Actualice en el Odoo de origen sin desinstalar. Sustituya la carpeta, reinicie Odoo y pulse **Actualizar** en Aplicaciones.

El módulo busca por nombre completo (sin distinguir mayúsculas) y por NIF. Si encuentra varios registros con el mismo NIF, elige el único que coincide también por nombre. Si el nombre se repite, busca el NIF que distingue la ficha. Si solo coincide un criterio, admite una ficha única siempre que los datos disponibles sean compatibles. Si el nombre apunta a una ficha y el NIF a otra, o varias fichas comparten ambos datos, muestra los ID candidatos en el historial (hasta diez). No selecciona el primer resultado. Revise las coincidencias que dependan solo de un nombre, especialmente cuando se trate de personas con nombres comunes.

La regla se aplica a los proveedores de las tarifas. La identificación del producto por referencia interna y los vínculos de plantilla se mantienen. Se buscan contactos principales activos, compartidos o de la compañía remota. Una incidencia de proveedor impide procesar esa tarifa. En un envío real pueden aplicarse otros cambios del producto.

**Equivalencias de proveedores** es opcional. Si el nombre y el NIF siguen sin distinguir dos contactos, abra Inventario → Sincronización de productos → Ajustes y entre en el destino. Seleccione el proveedor de origen y escriba el ID del contacto correcto en destino. Guarde la conexión y los ajustes. Pulse **Probar conexión** y repita el envío en una base de pruebas. Use el ID de Contactos, nunca el de la tarifa o la plantilla.

La equivalencia manual prevalece para ese proveedor en ese destino. Requiere que ambas fichas tengan el mismo NIF. Si el ID deja de cumplir las comprobaciones, se detiene esa tarifa. Las tarifas de origen de proveedores excluidos se omiten incluso si tienen equivalencia. La línea adicional de Óptima es independiente. Si una tarifa ya vinculada pertenece a un contacto distinto del seleccionado para el mismo proveedor, revise la línea antes de continuar.

## Acceso con contraseña · 18.0.1.0.6

1. Actualice el módulo en el Odoo de origen sin desinstalarlo. Se conservan las conexiones, los vínculos, los trabajos y las credenciales anteriores.
2. En cada destino indique el login con el que entra en ese Odoo en **Usuario técnico**. En **Password** escriba la contraseña de esa misma cuenta. Guarde la ficha y los ajustes generales. El campo vuelve a mostrarse vacío.
3. Al guardar una contraseña sustituye la credencial anterior de ese destino. Si deja el campo vacío, se conserva lo que ya había, incluso si era una clave API. Cada módulo tiene ajustes independientes.
4. Pulse **Probar conexión** y compruebe el resultado antes de activar la programación. La prueba y los envíos manuales y programados usan la misma contraseña. El destino debe permitir la autenticación por contraseña mediante XML-RPC.

**Docker.** Desde el contenedor de origen, `localhost` apunta al propio contenedor con la configuración de red habitual. Para otro contenedor de la misma red puede usar su nombre de servicio con el puerto interno, por ejemplo `http://odoo-destino:8069`. Si la URL guardada es incorrecta, deshabilite la conexión anterior y configure una nueva. Revise los vínculos antes de enviar datos.

## Actualización 18.0.1.0.5

La edición para el origen con comercio electrónico declara product, mail, stock, sale, product_brand, website_sale y website_sale_stock. Mantiene las vistas heredadas y los campos de sincronización de la 18.0.1.0.4. No añade la descripción HTML de la tienda al envío. No instala nada en los destinos.

1. En la copia de origen compruebe que utiliza product_brand, website_sale y website_sale_stock. Si algún módulo no está instalado, la actualización puede solicitar su instalación. Si utiliza otra implementación de marcas o tienda, revise el nombre técnico antes de continuar.
2. Sustituya la carpeta completa de Productos, sin mezclar versiones. Reinicie Odoo, actualice la lista de aplicaciones y pulse Actualizar en Productos • Actualizar Odoos. No desinstale el módulo. Puede pasar directamente desde una versión anterior.
3. Compruebe que hay un solo botón en la plantilla, el listado y la variante. Pruebe el asistente en una base de ensayo.
4. Si persiste un error de campo, consulte en modo desarrollador Ajustes → Técnico → Estructura de la base de datos → Campos. Busque el nombre técnico en product.template y revise sus módulos. En Ajustes → Técnico → Interfaz de usuario → Vistas localice las vistas que mencionan ese campo en la arquitectura. La dependencia puede faltar en el módulo que introdujo la vista.

Para una revisión conjunta se incluye docs/diagnostico.sql. Es una consulta opcional de solo lectura para PostgreSQL en la base de origen. Devuelve nombres técnicos y referencias de vistas, sin leer fichas de productos ni credenciales. No se ejecuta al instalar. Los identificadores externos orientan sobre los módulos que registraron cada campo. No demuestran por sí solos el orden de carga. Algunos campos de subformularios pertenecen a modelos relacionados. Revise las coincidencias antes de cambiar dependencias. Los campos manuales x_ no requieren necesariamente un complemento.

## Pruebas locales y paso a producción

Para actualizar, sustituya el directorio del módulo, reinicie Odoo y pulse Actualizar en Aplicaciones. Las conexiones anteriores se conservan.

Puede usar HTTP local con `http://localhost:8070`, `http://127.0.0.1:8070` o `http://[::1]:8070`. Use el puerto real del destino. localhost se conecta por IPv4. La conexión sale del servidor de origen, dentro de su contenedor si se utiliza Docker. Elija una base de pruebas distinta del origen y una contraseña de prueba de esa base. Guarde la conexión y pulse **Probar conexión**. HTTP no cifra el tráfico.

Para producción, deshabilite la conexión de ensayo y cree otra con la URL HTTPS, la base y una contraseña del destino real. Cada conexión tiene vínculos independientes. Revise las bajas antes del primer envío. No copie a producción los vínculos ni las credenciales de prueba.

## Instalación

1. Prepare copias de seguridad y un entorno de ensayo aislado de producción. Antes de arrancar una copia de un origen ya configurado, bloquee sus conexiones salientes o desactive el cron. Una copia puede conservar las credenciales y los trabajos pendientes.
2. Descomprima el ZIP en una carpeta incluida en `addons_path`. Debe existir `products_multi_odoo_sync/__manifest__.py`. Reinicie el servicio Odoo.
3. En modo desarrollador, actualice la lista de aplicaciones, quite el filtro «Aplicaciones», busque `products_multi_odoo_sync` e instálelo en origen. Requiere los módulos de origen indicados arriba. No requiere pandas ni openpyxl.
4. Entre en **Inventario → Sincronización de productos → Ajustes** con una cuenta del grupo Ajustes. Si la cuenta no ve Inventario, revise sus permisos de Inventario.
5. Compruebe que está activa la acción planificada **Productos: procesar sincronizaciones** y hay un trabajador cron disponible. Procesa también los envíos manuales. Detenga el script anterior al iniciar los envíos reales para no duplicar operaciones.

## Configuración

Cada compañía tiene sus propias conexiones. Añada una línea por destino y guarde la ficha y los ajustes antes de pulsar **Probar conexión**. El contador indica cuántas conexiones están habilitadas. Una conexión deshabilitada sigue acumulando cambios para poder reanudarla después.

| Campo | Qué indicar |
|---|---|
| URL | Dirección HTTP o HTTPS accesible desde el servidor de origen, sin ruta ni credenciales. Con HTTPS se verifica el certificado. |
| Base de datos | Nombre técnico de la base de destino. Evite alias que apunten al mismo destino o al origen. |
| Usuario técnico y Password | Login y contraseña del usuario en destino. En blanco se conserva la credencial actual. |
| ID de compañía remota | Cero usa la compañía principal del usuario técnico. En multicompañía conviene fijar un ID autorizado. |
| Idioma común | Por defecto es_ES. Debe estar activo en las dos bases. Determina el idioma de los textos del producto y de la denominación de compra. Las búsquedas usan siempre `es_ES`. |
| Autores | Vacío admite todos. Uno o más usuarios restringen el envío al último autor pendiente de la plantilla, variante, tarifa o atributo. Si no hay evento se usa el último editor de la plantilla. |
| Programación | Desactivada inicialmente. Al activarla, seleccione un usuario y la hora diaria. Procesa pendientes e incluye bajas vinculadas. |

La URL, la base y la compañía remota quedan fijas tras guardar para evitar reutilizar vínculos con otra base. Si necesita cambiarlas, deshabilite esa conexión y configure una nueva. Las conexiones de Contactos y de Productos son independientes.

El formulario oculta la contraseña. El módulo la guarda en una tabla privada del origen **sin cifrado en reposo**. Use una cuenta técnica con los permisos necesarios y proteja la base de datos, los registros y las copias de seguridad. Si cambia la contraseña en destino, actualícela en cada conexión que utilice esa cuenta.

La cuenta técnica necesita acceso a todos los productos y variantes del catálogo, incluidos los archivados. Debe poder leer unidades, categorías, compañías, monedas, idiomas, atributos y catálogos y modificar los registros que se deseen sincronizar. Si se activan proveedores, contenido web, costes o imágenes, también requiere los permisos correspondientes. La prueba de conexión comprueba autenticación y lectura.

## Primera carga

1. Configure un destino de ensayo. Revise las opciones de la siguiente tabla. Empiece con la programación desactivada.
2. Abra una ficha guardada y pulse **Actualizar Odoos: Productos**. Mantenga **Solo el producto abierto**, marque únicamente el destino de ensayo y pulse **Sincronizar**.
3. En **Inventario → Sincronización de productos → Historial**, abra la ejecución y recargue para consultar el avance. Revise duplicados, categorías, unidades, proveedores y campos personalizados.
4. Verifique en destino el precio, coste, referencias, atributos, imágenes y tarifas. Repita el envío para comprobar que no se duplica. Pruebe el archivo y la eliminación solo en copias.
5. La captura de cambios comienza al crear cada conexión. Puede enviar individualmente las fichas anteriores sin cambios pendientes.
6. Para el trabajo diario utilice **Todos los cambios pendientes**. Desde una variante, el alcance individual comprende su plantilla y todas sus variantes. El botón del listado permite abrir el asistente general.

## Opciones por destino y diferencias con el script

| Opción | Comportamiento |
|---|---|
| Precio de venta | Por defecto copia el PVP de origen desde el alta. También permite alta a cero con actualizaciones posteriores, o alta a cero conservando el PVP local después. La primera alternativa reproduce el paso de alta a cero del script. |
| Coste | Activo por defecto. Se envía el coste por variante. Revise el efecto en la valoración de inventario antes de activarlo en producción. Si el coste se gestiona en cada base, desmarque la opción. |
| Tarifas de proveedores | Activas. Se busca por nombre o NIF según las reglas de coincidencia anteriores. Se envían proveedor, producto o variante, mínimos, precio, moneda, vigencia, referencia y nombre del proveedor, plazo, secuencia y descuento cuando está disponible. Se informa de proveedores ausentes sin crear contactos. |
| Proveedores excluidos | Seleccione las fichas cuyas tarifas de origen se omiten en esta conexión. |
| Imagen e iconos | Imagen principal, imagen específica si existe y campos x_icono1 a x_icono8. También se gestionan x_url y x_almacen_local cuando existen. |
| Galería | Imágenes adicionales, títulos, vídeo y secuencia si el modelo de galería está disponible. |
| Web | Categorías públicas por ruta, mensaje de agotado, permitir venta sin existencias, visibilidad y umbral de disponibilidad. Se puede aplicar el umbral 100000 del script y mostrar disponibilidad en altas. La publicación en la tienda es independiente y viene desactivada. |
| Retirar líneas vinculadas | Desactivado inicialmente. Si se activa, comprueba los vínculos de tarifas e imágenes que han desaparecido en origen antes de eliminarlos en destino. No retira líneas ajenas ni proveedores excluidos. |

También se gestionan nombre, descripciones interna, de venta y compra, favorito, uso en ventas y compras, política de facturación, estado activo, categoría interna, marca, etiquetas, tipo, condición de almacenable, unidades y código de barras. Para productos nuevos se respeta el tipo de origen. Se conserva la configuración propia de impuestos y cuentas del destino. No se copian cantidades de existencias, movimientos, almacenes, compras, facturas, reglas de reabastecimiento ni listas de precios de venta. Cambiar el coste sí puede afectar a la valoración.

## Identidad, variantes e incidencias

- Cada variante, incluidas las archivadas, necesita una referencia interna única, sin espacios extremos. Se conservan ceros iniciales. La primera búsqueda comprueba los SKU en las variantes remotas y agrupa por plantilla. Si hay varias plantillas candidatas, referencias vacías o duplicadas, la operación se detiene para ese producto. Nunca se empareja exclusivamente por nombre.
- Tras un envío real queda una equivalencia local por destino con ID remoto, fecha de creación y referencias verificadas. Así se puede cambiar una referencia sin generar una segunda plantilla. Para resolver una incidencia utilice **Vincular ficha** en Ajustes con el ID de la plantilla remota y su nombre exacto en español. No use el ID de una variante. Sustituir un vínculo reinicia el seguimiento de sus líneas. Sincronice de nuevo antes de tramitar bajas.
- Las categorías interna y web se resuelven por jerarquía. Deben existir en destino. Las unidades deben coincidir en nombre, categoría y factor. Los tipos y unidades incompatibles requieren revisión. No se convierten monedas de compañía automáticamente. La marca, las etiquetas y los atributos o valores ausentes se pueden crear si el modelo existe y hay permisos.
- Se agrupan todos los valores en una línea por atributo. Los SKU, códigos de barras, costes e imágenes de las variantes se asignan por combinación de atributo y valor. Se comparan los suplementos de precio salvo si se conserva el PVP local. Los modos de generación incompatibles, productos combinados, altas dinámicas, combinaciones excluidas o cambios que podrían destruir variantes requieren preparación manual.
- Al procesar una ficha prevalece el origen, incluidos los vaciados. Los cambios hechos exclusivamente en destino se corrigen al reenviar la ficha. Los cambios directos sobre una imagen de galería o el nombre de un catálogo relacionado que no guarden la plantilla pueden requerir un envío individual.
- Archivar o reactivar en origen transmite el estado. Una eliminación explícita solo se intenta con vínculo, fecha y conjunto de referencias comprobados. Si Odoo rechaza el borrado se intenta archivar. Ante pérdida de conexión se registra la incertidumbre sin lanzar una operación destructiva adicional. No se reconstruyen bajas anteriores a la captura de eventos.
- El usuario solicitante necesita crear y editar productos y poder leer los datos incluidos. Una operación puede quedar parcialmente aplicada, por ejemplo si se actualiza la plantilla pero falla una tarifa. Los destinos son transacciones independientes. Ante una incidencia revise el detalle y utilice **Reintentar destinos con incidencias**. El asistente propone el mismo alcance. Seleccione pendientes para no volver a comparar el catálogo completo.
- Cada compañía conserva sus siete últimas ejecuciones terminadas, incluidas las automáticas. Los vínculos y pendientes se conservan aparte. El usuario ve sus envíos y los administradores ven los de sus compañías. El ID local cero indica una incidencia general de conexión o de trabajo.

## Comprobaciones

Las pruebas aisladas se ejecutan desde la carpeta del módulo con Python y un destino simulado.

```bash
python3 tests/test_daily.py
python3 tests/test_catalog.py
```

Para ejecutar también las pruebas de integración incluidas, use una base desechable de Odoo 18 con la ruta de complementos configurada.

```bash
odoo-bin -d prueba_productos -i products_multi_odoo_sync --test-enable --test-tags /products_multi_odoo_sync --stop-after-init
```

La entrega se ha probado con datos simulados y comprobaciones estáticas del código, las vistas y el paquete. No se ha instalado en un servidor Odoo 18 ni se han utilizado bases reales.
