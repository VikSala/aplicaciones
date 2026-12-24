# Actualizar Odoos: Contactos

Módulo para Odoo 18 Community · 18.0.1.0.15 · LGPL-3

Distribuye los cambios de una compañía de origen a una o varias bases Odoo 18 mediante XML-RPC. Se instala **solo en el servidor de origen**. Los destinos usan la API estándar y no necesitan campos adicionales. Cada conexión tiene sus propios vínculos y pendientes. El ordenador desde el que se pulsa el botón se puede apagar una vez encolado el trabajo.

## Coincidencias en español

Active **Español (España)** en ambas bases. La conexión comprueba que esté disponible antes de escribir. Las búsquedas de contactos, empresas, condiciones de pago de cliente y proveedor, tarifas y monedas, etiquetas y etiquetas superiores y posiciones fiscales usan `es_ES`. Al vincular manualmente, indique el nombre que muestra el destino en español. El idioma preferido de cada contacto se conserva.

## Posición fiscal del contacto

Esta edición parte de la versión 18.0.1.0.14. Conserva los permisos originales y el filtro **Autores** también para el envío individual. Deje **Autores** vacío si quiere incluir los cambios de todos los usuarios. No precisa configurar una nueva opción.

Para resolver `property_account_position_id`, se compara el nombre exacto de la posición fiscal que Odoo muestra en español de España (`es_ES`) en origen y destino, con independencia del idioma de ambos usuarios. El módulo no busca en inglés ni en otros idiomas. Compruebe que el español esté activo y que el nombre en español figure correctamente en ambas bases.

Se acepta un único registro activo con ese nombre en la compañía de destino o compartido. Si falta el idioma, no hay coincidencia o hay varias, el historial lo indica. No se crean posiciones fiscales ni se copian los ID de origen.

Si no se encuentra equivalencia, el campo se omite y el historial identifica la incidencia. En una modificación se conserva la posición de destino. En un alta se deja que el destino aplique sus valores predeterminados. La lista de campos enviados en el detalle no representa errores adicionales.

Si la ficha ya se creó, conserve el contacto remoto y su vínculo. Revise la posición fiscal del contacto de origen y compruebe su equivalente en la compañía de destino. Tras corregir la causa, abra el contacto en origen, elija **Solo el contacto abierto** y marque únicamente el destino afectado. El módulo comprobará la identidad del vínculo antes de actualizar la ficha existente. La sincronización vuelve a comparar todos los campos gestionados del contacto.

## Asistente de sincronización

1. **Solo el contacto abierto** aparece seleccionado al abrir el asistente. Desde una lista, seleccione una única fila para el envío individual.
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

## Contacto eliminado manualmente en destino

Si desea volver a dar de alta una ficha que borró en destino, abra el contacto en origen, seleccione **Solo el contacto abierto** y marque únicamente el destino afectado. Pulse **Sincronizar** y revise el resultado en el historial.

El envío individual comprueba el ID por lectura directa y repite las búsquedas de identidad, incluidas las fichas archivadas. Si falta acceso, falla la lectura o ya hay una ficha coincidente, el módulo se detiene. Revise las coincidencias en destino antes de usar **Vincular ficha**. Si falta la empresa matriz, sincronícela primero.

Tras verificar la nueva ficha, el envío real guarda el ID y la fecha de creación y descarta las asociaciones bancarias de la ficha eliminada. Si se sincronizan cuentas, se comprueban para el contacto nuevo. El historial conserva los ID de la ficha anterior y de la nueva.

Los envíos automáticos y los envíos de pendientes no recrean contactos vinculados que se hayan eliminado en destino.

## Altas y actualizaciones de contactos · 18.0.1.0.5

Sustituya la carpeta en el Odoo de origen, reinicie el servicio y pulse **Actualizar** en Aplicaciones. Conserve la instalación para mantener las conexiones y los vínculos.

Las notas internas del contacto (`comment`) y otros textos HTML conservan sus etiquetas al codificarse para XML-RPC. Compruebe el resultado con una ficha de prueba que incluya una nota con formato. Pruebe un alta y luego una modificación.

El historial indica el paso y el modelo, distingue los campos identificados de los campos enviados y limita el detalle a 4.000 caracteres. Cuando el destino rechaza la operación sin dar un campo concreto, revise los registros del servidor en la hora indicada. El módulo evita incluir el texto completo de las respuestas de error o los valores bancarios. Si una ficha se creó antes de una incidencia posterior, compruebe su ID antes de reintentar.

## Coincidencias por nombre o NIF · 18.0.1.0.4

Actualice en el Odoo de origen sin desinstalar. Sustituya la carpeta, reinicie Odoo y pulse **Actualizar** en Aplicaciones.

El módulo busca por nombre completo (sin distinguir mayúsculas) y por NIF. Si encuentra varios registros con el mismo NIF, elige el único que coincide también por nombre. Si el nombre se repite, busca el NIF que distingue la ficha. Si solo coincide un criterio, admite una ficha única siempre que los datos disponibles sean compatibles. Si el nombre apunta a una ficha y el NIF a otra, o varias fichas comparten ambos datos, muestra los ID candidatos en el historial (hasta diez). No selecciona el primer resultado. Revise las coincidencias que dependan solo de un nombre, especialmente cuando se trate de personas con nombres comunes.

Se respetan los vínculos ya guardados, las referencias de sincronización y las protecciones de usuarios y compañías. Se verifica el tipo de contacto y la empresa matriz. En contactos dependientes el NIF heredado no identifica por sí solo a una persona. Un correo que apunte exclusivamente a otra ficha bloquea la vinculación. Si el origen tiene el NIF vacío, se conserva el de destino, incluso en envíos posteriores. Para resolver una duda use **Vincular ficha** y compruebe el ID y el nombre del contacto remoto antes del envío.

## Acceso con contraseña · 18.0.1.0.3

1. Actualice el módulo en el Odoo de origen sin desinstalarlo. Se conservan las conexiones, los vínculos, los trabajos y las credenciales anteriores.
2. En cada destino indique el login con el que entra en ese Odoo en **Usuario técnico**. En **Password** escriba la contraseña de esa misma cuenta. Guarde la ficha y los ajustes generales. El campo vuelve a mostrarse vacío.
3. Al guardar una contraseña sustituye la credencial anterior de ese destino. Si deja el campo vacío, se conserva lo que ya había, incluso si era una clave API. Cada módulo tiene ajustes independientes.
4. Pulse **Probar conexión** y compruebe el resultado antes de activar la programación. La prueba y los envíos manuales y programados usan la misma contraseña. El destino debe permitir la autenticación por contraseña mediante XML-RPC.

**Docker.** Desde el contenedor de origen, `localhost` apunta al propio contenedor con la configuración de red habitual. Para otro contenedor de la misma red puede usar su nombre de servicio con el puerto interno, por ejemplo `http://odoo-destino:8069`. Si la URL guardada es incorrecta, deshabilite la conexión anterior y configure una nueva. Revise los vínculos antes de enviar datos.

## Pruebas locales y paso a producción

Para actualizar, sustituya el directorio del módulo, reinicie Odoo y pulse Actualizar en Aplicaciones. Las conexiones anteriores se conservan.

Puede usar HTTP local con `http://localhost:8070`, `http://127.0.0.1:8070` o `http://[::1]:8070`. Use el puerto real del destino. localhost se conecta por IPv4. La conexión sale del servidor de origen, dentro de su contenedor si se utiliza Docker. Elija una base de pruebas distinta del origen y una contraseña de prueba de esa base. Guarde la conexión y pulse **Probar conexión**. HTTP no cifra el tráfico.

Para producción, deshabilite la conexión de ensayo y cree otra con la URL HTTPS, la base y una contraseña del destino real. Cada conexión tiene vínculos independientes. Revise las bajas antes del primer envío. No copie a producción los vínculos ni las credenciales de prueba.

## Instalación

1. Haga copias de seguridad y pruebe primero con bases de ensayo **aisladas de producción**. Antes de iniciar una copia del origen, desactive sus tareas planificadas o bloquee las conexiones salientes. Una copia puede conservar las credenciales, las correspondencias y los envíos pendientes.
2. Descomprima el ZIP en una ruta de complementos incluida en `addons_path`. Debe quedar `contacts_multi_odoo_sync/__manifest__.py`. El proceso de Odoo necesita acceso de lectura.
3. Reinicie Odoo, active el modo desarrollador, actualice la lista de aplicaciones y quite el filtro «Aplicaciones». Busque `contacts_multi_odoo_sync` e instálelo. Requiere Contactos y Correo. No requiere instalar paquetes Python adicionales.
4. Compruebe que esté activa la acción planificada **Contactos: procesar sincronizaciones**, con al menos un trabajador de cron operativo. Atiende envíos manuales aun cuando el envío automático esté desactivado.
5. Suspenda el script anterior al comenzar la sincronización real. Evite que dos procesos escriban en los mismos contactos.

## Ajustes de la compañía activa

En **Contactos → Configuración → Ajustes**, los usuarios del grupo Ajustes pueden añadir tantos destinos como necesiten. El contador muestra los habilitados. Para varias compañías configure por separado y evite enviar la misma ficha compartida al mismo destino desde dos orígenes.

- **Autores** vacío incluye a todos. Si se seleccionan usuarios, se toma el autor del último cambio pendiente de la ficha o de sus cuentas. Sin eventos se usa el último editor del contacto. El filtro se aplica tanto a la ficha abierta como a los cambios pendientes. El autor y la persona que pulsa el botón pueden ser distintos.
- Para cada destino, indique nombre, URL sin ruta, base, login, contraseña y, si procede, el ID de compañía remoto. Cero utiliza la compañía principal del usuario técnico. Use un ID fijo en destinos multicompañía. Utilice una URL distinta del origen y no cree dos alias del mismo destino. La conexión se hace desde el servidor Odoo de origen.
- Con HTTPS use un certificado válido y de confianza para ese servidor. La URL, la base y la compañía remota quedan fijas una vez guardadas. Si cambia el servidor, deshabilite la conexión previa y prepare otra. Una conexión deshabilitada sigue acumulando cambios para su reanudación.
- Cree una cuenta técnica por destino con acceso a las compañías y contactos previstos, incluidas las fichas archivadas. Necesita leer las relaciones empleadas, crear y modificar contactos y, si corresponde, eliminar contactos y administrar cuentas bancarias. El permiso de borrado permite eliminaciones reales. Si falta, se intentará archivar. No se requieren permisos para crear usuarios.
- El formulario oculta la contraseña. El módulo la guarda en una tabla privada del origen **sin cifrado en reposo**. Use una cuenta técnica con los permisos necesarios y proteja la base de datos, los registros y las copias de seguridad. Si cambia la contraseña en destino, actualícela en cada conexión que utilice esa cuenta.
- Guarde el formulario y los ajustes. Pulse **Probar conexión**. Se validan autenticación, lectura de fichas y comerciales configurados. Los permisos de escritura y las restricciones de negocio solo se comprueban en operaciones reales.
- Introduzca las equivalencias de comerciales mediante usuario local y login remoto. Sin equivalencia se busca el mismo login activo. Si no se encuentra, se conserva el valor remoto y se registra una incidencia. No se crean usuarios, tarifas ni catálogos.
- Active las cuentas bancarias y la imagen según convenga. Para el nombre comercial indique el nombre técnico de un campo de texto que exista en ambas bases. Dejar en blanco omite este campo.
- La programación comienza desactivada. Si la activa, seleccione usuario y hora diaria. Solo procesa pendientes e **incluye las bajas**. Las ejecuciones pueden comenzar en el siguiente ciclo del cron.

## Primer envío recomendado

1. Verifique que las referencias del tipo `ORIGEN_145` de cada destino pertenecen al origen actual. Desmarque la compatibilidad con el script anterior si hay dudas.
2. En una ficha guardada, pulse **Actualizar Odoos: Contactos**. Mantenga **Solo el contacto abierto**, marque únicamente el destino de ensayo y pulse **Sincronizar**.
3. Consulte **Contactos → Historial de sincronización**. Las filiales cuya matriz todavía no existe pueden requerir una segunda pasada.
4. Para una coincidencia dudosa, use **Vincular ficha** en el destino de Ajustes, verifique el ID remoto y escriba su nombre exacto en español. Sustituir un vínculo reinicia el seguimiento de sus cuentas y no borra el registro anterior.
5. Verifique un alta, una edición, una segunda ejecución sin cambios y una baja de una ficha de prueba. Repita el procedimiento con cada destino de ensayo.
6. Para el uso habitual seleccione **Todos los cambios pendientes**. La captura de cambios empieza al configurar cada conexión. Puede enviar individualmente las fichas anteriores sin cambios pendientes.

## Comportamiento y límites

- Los usuarios internos con permisos de creación y edición de contactos pueden solicitar un envío. Se respetan las reglas de lectura y escritura del solicitante en las fichas locales. El botón del listado vuelve a comprobar los permisos en servidor. La opción de ficha individual requiere una ficha abierta o una sola seleccionada.
- La prioridad corresponde al origen. Al procesar una ficha se comparan los valores gestionados, incluidos campos vacíos, etiquetas y estado activo. Una modificación hecha únicamente en destino se sobrescribe al volver a enviar la ficha individualmente o tras otro cambio local. No hay lectura periódica de cambios remotos para importar al origen.
- Se conserva el vínculo local con el ID remoto y su fecha de creación. En la primera coincidencia se comprueba la marca de sincronización, después la referencia heredada si está habilitada y después el nombre o NIF con las comprobaciones de identidad, dependencia y correo indicadas arriba. Los registros nuevos llevan en Referencia una marca `SYNC_<UUID de la base>_<ID local>` para reconocer reintentos tras un corte. Las referencias preexistentes se respetan.
- Se excluyen fichas de usuarios, la propia ficha de las compañías, direcciones privadas y contactos de otra compañía. Las direcciones y personas dependientes requieren una matriz vinculada. Si su ID la sitúa después de la filial, reintente las incidencias una vez vinculada.
- Se envían nombre, tipo, dirección, país, provincia, NIF, cargo, teléfono, móvil, correo, web, idioma, notas internas, etiquetas, comercial y, si están disponibles, tarifa, condiciones de pago y posición fiscal. Los países y provincias se resuelven por código y los catálogos por nombre, con moneda para tarifas. Revise que las traducciones y los nombres coincidan. Las coincidencias ausentes o múltiples se notifican. No se envían documentos, contraseñas de usuarios, mensajes ni actividades. El contexto limita las notificaciones estándar, pero pueden intervenir automatizaciones propias de cada base.
- **Archivar en origen** transmite el estado archivado y permite reactivar. **Eliminar en origen** deja una baja explícita. Solo se intenta eliminar la ficha remota si hay un vínculo verificado. Si Odoo rechaza la operación, se intenta archivar. Con dependientes se archiva directamente para protegerlos. Si cambia la identidad, desaparece la ficha o falla la red, se informa y se deja pendiente para revisión. El primer envío no puede reconstruir eliminaciones anteriores a la captura de eventos.
- Se identifica cada número de cuenta normalizado. El vínculo conserva una huella, el ID remoto y su fecha de creación. Se añaden los números nuevos y se archivan los retirados previamente vinculados, sin sobrescribir un número ni transferir confianza para pagos. Las cuentas ajenas al vínculo se conservan. Se bloquean bajas de cuentas validadas o con estado de confianza desconocido y se informa de alteraciones en destino. El acceso parcial del solicitante a cuentas genera una incidencia.
- Cada ejecución se procesa por lotes. La vista del historial se actualiza al recargar. Los envíos finalizados generan un aviso en la sesión. Las comprobaciones automáticas sin pendientes se registran en silencio. Cada compañía conserva sus siete últimas ejecuciones terminadas, incluidas las automáticas, con el detalle de operaciones e incidencias. Los usuarios ven sus ejecuciones y Ajustes ve todas las de sus compañías autorizadas. Los vínculos y pendientes son independientes de ese límite.
- Los destinos no comparten una transacción. Si una operación falla, los cambios ya aceptados pueden permanecer. Se continúa con las demás fichas o destinos. Un error de conexión inicial afecta al destino completo. **Reintentar destinos con incidencias** abre el asistente con el mismo alcance y los destinos afectados. Para reintentar solo los pendientes seleccione ese alcance. Un ID local cero indica una incidencia general.
- Tras restaurar, sustituir o clonar bases, detenga los envíos y revise las correspondencias antes de reanudarlos. Una eliminación real solo puede revertirse recuperando datos de una copia de seguridad.

## Verificación

Desde la carpeta del módulo, las pruebas aisladas se ejecutan sin Odoo ni conexión a la red.

```bash
python3 tests/test_daily.py
python3 tests/test_engine.py
python3 tests/check_transfer.py
```

Para ejecutar también las pruebas de integración utilice una base desechable de Odoo 18 con la ruta de complementos configurada. Los destinos de las pruebas están simulados.

```bash
odoo-bin -d prueba_ocos -i contacts_multi_odoo_sync --test-enable --test-tags /contacts_multi_odoo_sync --stop-after-init
```

Antes de usar datos reales valide con dos copias aisladas la visualización del botón, la configuración, los permisos, la cola, las relaciones contables, las bajas y el archivo alternativo. Los ensayos locales de esta entrega no incluyen una instalación de Odoo ni PostgreSQL.
