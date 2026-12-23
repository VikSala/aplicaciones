# Plataforma de Control v1.0.2 — Calendarios propios, agentes IA e ICS

Cuarta entrega de Calendarios sobre la v0.9.3. Consulta **[CALENDARIOS_CUARTA_ENTREGA_v1.0.0.md](CALENDARIOS_CUARTA_ENTREGA_v1.0.0.md)** para acceso de agentes de IA, suscripciones ICS, límites de seguridad, pruebas e instalación. Conserva la PWA, las notificaciones y los paneles Odoo; no introduce Alembic ni cambios destructivos de tablas. 

# Plataforma de Control v0.9.2 — Segunda entrega Calendarios

Consulta [CALENDARIOS_SEGUNDA_ENTREGA_v0.9.2.md](CALENDARIOS_SEGUNDA_ENTREGA_v0.9.2.md). Basada en v0.9.1, sin retirar los componentes existentes.

# ACTUALIZACIÓN v0.9.1 — CALENDARIOS SOBRE LA BASE REAL v0.8.2

Consulta [INTEGRACION_CALENDARIOS_v0.9.1.md](INTEGRACION_CALENDARIOS_v0.9.1.md). Se conservan las correcciones de selectores del archivo .7z.

# Plataforma de Control — Bloque C optimizado / v0.8.2

> **Actualización 0.8.2:** extracción comercial limitada a 12 meses, hasta 5.000 pedidos y 20.000 líneas. Consulta `BLOQUE_C_OPTIMIZACION_v0.8.2.md` para detalles, límites y pruebas.

Ver `BLOQUE_C_ECOMMERCE_AVANZADO.md` para los indicadores de pedidos, rankings, filtros y el ámbito contable de facturas; los cobros bancarios no se infieren.


Esta entrega implementa **sincronización incremental, reutilización segura de lecturas, histórico de indicadores observado y gestión de archivados/eliminaciones** sobre la versión 0.6.0. **No incorpora Alembic ni scripts de migración**; una nueva tabla de caché se crea automáticamente sin modificar las tablas anteriores. Consulta **[BLOQUE_B_SINCRONIZACION_HISTORICO.md](BLOQUE_B_SINCRONIZACION_HISTORICO.md)** antes de actualizar. Conserva `.env` y los volúmenes existentes y realiza copia de seguridad de PostgreSQL.

---

# Plataforma de Control — Bloque A / v0.6.0

Esta entrega amplía **Gestión avanzada de tarjetas** sobre la v0.5.0 existente: edición completa, duplicación, ordenación y selectores de compañías, usuarios, empleados y proyectos desde Odoo. No hay cambios de esquema PostgreSQL y **no se usa Alembic**. Lee primero **[BLOQUE_A_GESTION_TARJETAS.md](BLOQUE_A_GESTION_TARJETAS.md)** para el comportamiento, la actualización y las pruebas.

**Aviso:** si cambias el tipo, origen, compañía o filtros de una tarjeta se requiere confirmación y se elimina su histórico de snapshots de esa tarjeta antes de resincronizar. Si solo cambias el título o el orden, no afecta a los snapshots. No incluyas credenciales `.env` en ningún ZIP distribuido.

---

# Plataforma de Control — Fase 5 / v0.5.0

Esta actualización incorpora estabilización del worker, verificación de servicios, endurecimiento del despliegue y herramientas de operación sobre **la v0.4.6**. No reemplaza usuarios, datos, alertas, conexiones ni métricas. **Lee primero [FASE5_ESTABILIZACION.md](FASE5_ESTABILIZACION.md)** para las instrucciones de actualización, respaldos, HTTPS opcional y pruebas de aceptación.

> Estado: 100 % de las pruebas automatizadas ejecutables en este entorno pasando, pero **despliegue real con Docker/Odoo/SMTP todavía pendiente de validar**. Las fases originales 0–9 no están todas completadas funcionalmente.

---

## v0.4.6 — Corrección del refresco de Proyectos (Instalaciones)

Consulta también `CAMBIOS_V046_REFRESCO_PROYECTOS.md` para el procedimiento de actualización y las pruebas.

- Corregido el ciclo de vida del panel de Proyectos: cuando Odoo entrega una nueva instantánea (`observed_at`), React **desmonta la tabla anterior y monta una sola tabla nueva**. El refresco automático de 12 segundos sin nuevos datos conserva el mismo componente. El control se sigue identificando por su propio ID, por lo que cambiar de control continúa desmontando la vista anterior.
- La tabla se memoriza con `React.memo` para evitar reconciliaciones innecesarias cuando sus propiedades no cambian.
- El filtro de etapa se conserva durante las resincronizaciones en el `sessionStorage`, de forma independiente para cada control; la anchura personalizada de la columna Proyecto sigue conservándose.
- Al reemplazar una tabla se liberan los eventos globales de redimensionado de columna, incluso si se estaba arrastrando el separador.
- Sin cambios en datos, cálculos, API, modelos de Odoo, PostgreSQL, usuarios, conexiones, alertas o correos. No es necesario sincronizar para aplicar la corrección visual.

**Actualizar desde v0.4.5:** realizar copia de seguridad, conservar `.env`, reemplazar los archivos de la carpeta `plataforma_control_mvp` por este ZIP y ejecutar `docker compose up --build -d`. Cerrar la pestaña antigua y abrir de nuevo. No usar `docker compose down -v`.

**Comprobar en navegador:** entrar en Instalaciones, contar una única sección «Proyectos», pulsar Sincronizar varias veces (esperar a que termine cada una), mantener abierta la pantalla durante varios ciclos de refresco y verificar que continúa apareciendo una sola tabla. Después cambiar de control y volver.

**Limitación de la validación:** pruebas automatizadas de backend, lógica de frontend, comprobación de estructura y sintaxis TSX realizadas; la ejecución del navegador con Next.js 16 / React 19 y el build de Docker no están disponibles en este entorno y deben verificarse en la instalación real.

---

## v0.4.5 — Ajuste de cabecera en Proyectos

Cabecera simplificada: título y orden a la izquierda, selector de etapas y Exportar CSV a la derecha. Sin etiqueta ni contador redundantes. Compatible con móviles; sin cambios de base de datos. Consulta `CAMBIOS_V045_CABECERA_PROYECTOS.md`.

## Historial v0.4.4 — Interfaz para producción

Consulta **`CAMBIOS_V044_UI_PRODUCCION.md`**. Esta actualización añade el favicon, limpia textos técnicos en todos los controles, oculta el indicador de conflictos y coloca los botones de exportación junto a sus filtros/encabezados. Conserva los datos, alertas existentes y la rentabilidad oficial de los proyectos. No requiere migración ni nueva sincronización.

---

## Actualización v0.4.3 — rentabilidad oficial de Odoo en la ficha de proyecto

Consulta **`CAMBIOS_V043_RENTABILIDAD.md`** para la explicación técnica, permisos, validación y actualización. La nueva ficha consulta el método estándar `project.project.get_panel_data()` al abrirse y muestra la tabla de rentabilidad de Odoo; no calcula por su cuenta márgenes sumando pedidos. No se modifica la base PostgreSQL ni se necesitan nuevas sincronizaciones.

---

## Actualización correctiva 0.4.2 — tablas repetidas y acceso a Odoo

Consulta `CAMBIOS_V042_INTERFAZ_PROYECTOS.md` para las correcciones, pruebas y procedimiento de actualización.

# Plataforma de Control — Fase 4 / v0.4.1 (mejoras de Proyectos)

## Corrección v0.4.1 — Instalaciones

- Las etapas procedentes de Odoo se muestran en español para las combinaciones conocidas de ID y nombre: `1 / To Do` → **Pendientes**, `2 / In Progress` → **En ejecución**, `3 / Done` → **Finalizado y cobrado**; `6 / Finalizado y pasado a cobro` se mantiene. Otras etapas no se renombran por su ID sin contrastar el nombre para evitar errores en otras bases de datos. La interfaz corrige también las instantáneas anteriores.
- La columna «Advertencias» con conflictos/repartos desaparece de la tabla de proyectos. La exportación CSV deja de incluir dichas columnas y añade la **última modificación UTC**.
- Orden real **más recientemente modificado primero**, usando `project.project.write_date` de Odoo, y ID descendente en empates. **No** usa fecha de creación ni fecha de los pedidos o tareas relacionados. El usuario debe pulsar **Sincronizar** una vez para incorporar fechas y estadísticas nuevas.
- Pulsando el nombre de un proyecto se abre una ficha dentro de Plataforma de Control con etapa, tareas abiertas/cerradas (si Odoo concede acceso), líneas analíticas, horas candidatas, pedidos de compra, compromisos por divisa y fechas del proyecto. No confundir horas candidatas con costes ni compras con costes contabilizados.
- Botón **Ver tablero en Odoo**: construye el enlace usando el ID real del proyecto y la URL de la conexión, con `/odoo/action-540/<id>/project-dashboard` *únicamente para* `optimaluz.com`, donde esa acción se ha confirmado por el ejemplo aportado. Otras conexiones reciben un botón **Ver proyecto en Odoo** con el enlace estándar a la ficha `project.project`, ya que no se conoce su ID de acción de tablero.
- La rentabilidad oficial, ventas vinculadas, facturación y sobrecostes no se replican: los vínculos de imputación siguen pendientes de validación contable. Para consultarlos se usa el tablero de Odoo.
- No hay escrituras en Odoo ni cambios de esquema PostgreSQL. Las fuentes/compañías, controles, usuarios, avisos y correo mantienen su configuración.

### Actualizar desde v0.4.0

1. Haz una copia de seguridad y **conserva tu `.env`**. El ZIP no lo incluye.
2. Sustituye los archivos actuales de `plataforma_control_mvp` por los de este ZIP (sin crear una carpeta `plataforma_control_mvp` anidada).
3. Desde la carpeta con `docker-compose.yml`, ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Abre el control **Instalaciones**, pulsa **Sincronizar** y espera a que finalice. Comprueba que el primer proyecto es el que tiene `write_date` más reciente en Odoo. Pulsa en un proyecto y prueba el botón al tablero.

**No ejecutes `docker compose down -v`**. Esta versión no necesita migrar PostgreSQL.

### Pruebas

Se han pasado 38 pruebas del backend y 10 pruebas Node sobre la lógica TypeScript de la interfaz (incluida la regresión de análisis temporales). Sintaxis TS/TSX comprobada. **No se ha ejecutado compilación completa de Next.js o Docker en el entorno de entrega**, por no contar con paquetes npm locales ni acceso a instalar esas dependencias. Validar el build con `docker compose up --build -d` al actualizar.

---

# Plataforma de Control — Fase 4 / v0.4.0

La Fase 4 incorpora **notificaciones opcionales por correo e informes periódicos**. Parte de la versión correctiva **v0.3.1** y conserva los controles Odoo de solo lectura, las preferencias, las alertas existentes, los análisis temporales y las exportaciones.

## Novedades y reglas de envío

- **Mi cuenta → Notificaciones por correo**: cada persona indica libremente una dirección empresarial (aunque utilice DNI o alias como nombre de acceso), activa o desactiva el correo de alertas y elige su severidad mínima.
- **Correos de nuevas alertas**: se ponen en cola solo cuando una regla pasa a activa desde inactiva y las preferencias del propietario lo autorizan. La condición debe seguir activa antes del envío. Reconocer un aviso no crea un segundo correo. Los errores de sincronización y snapshots incompletos no generan falsas alertas.
- **Informe diario o semanal**: opcional, diario o los lunes, con una hora de 00 a 23 en **Europe/Madrid** (horario de verano/invierno incluido). Solo incluye la foto de los últimos indicadores no provisionales (máximo tres por control), avisos abiertos y la fecha de sincronización. No incorpora clientes, documentos contables, detalles de pedidos ni rentabilidad inventada. Si faltan datos muestra una advertencia.
- **Cola persistente PostgreSQL**: retiene intentos, clases de error, envío y fecha de envío. Máximo **3 intentos**, con reintentos aproximados de 1 y 5 minutos. Los trabajos duplicados de un mismo evento / período se evitan mediante clave única. Un reinicio tras una interrupción en mitad del envío SMTP podría causar una segunda entrega, dada la naturaleza *at least once* del protocolo: no se promete exactamente-una-vez.
- **Correo de prueba**, limitado a tres por usuario y hora, sin incluir datos de Odoo. El historial muestra 40 entregas recientes de cada usuario y los nombres genéricos de los errores, nunca mensajes SMTP completos.
- **Sin configuración SMTP, no se envía nada**. Todas las preferencias son desactivadas por defecto. No se almacena ningún secreto SMTP en el navegador.

## Configurar SMTP (administrador)

En el archivo `.env` ya existente, añadir o completar, adaptando a la pasarela de correo de tu empresa:

```dotenv
SMTP_HOST=smtp.tuempresa.es
SMTP_PORT=587
SMTP_USERNAME=notificaciones@tuempresa.es
SMTP_PASSWORD=CONTRASENA_DEL_SERVICIO
SMTP_FROM=notificaciones@tuempresa.es
SMTP_STARTTLS=true
SMTP_SSL=false
SMTP_TIMEOUT_SECONDS=15
```

- La plataforma **requiere cifrado TLS**: puerto 587 con STARTTLS o puerto 465 con `SMTP_SSL=true` y `SMTP_STARTTLS=false`. Nunca desactives ambos. Algunas cuentas Microsoft 365 y Google Workspace requieren credenciales de aplicación o configuración de SMTP AUTH de acuerdo con sus políticas.
- El dominio `SMTP_FROM` debe estar autorizado por tu servidor de correo. No necesitas crear un correo para cada usuario de acceso; cada persona puede designar su propia dirección de destino.
- Asegura que Docker permite conexión saliente al servidor SMTP. Para uso real, protege el `.env`, los backups y el acceso HTTPS a la plataforma; no compartas credenciales ni exportes los correos a terceros.
- Después de editar `.env`, aplica la configuración:

```bash
docker compose up -d --force-recreate api worker
```

Desde **Mi cuenta** cada usuario puede guardar su correo, habilitar los avisos o informes y enviar una prueba. La confirmación de *en cola* no es garantía de entrega: revisar **Últimos envíos** y el buzón real.

## Actualización desde Fase 3 v0.3.1

1. Antes de reemplazar nada, conserva el archivo `.env` (especialmente `ENCRYPTION_KEY`) y realiza un respaldo de PostgreSQL con los contenedores iniciados:

   ```bash
   docker compose exec -T db pg_dump -U control -d control > respaldo_antes_fase4.sql
   ```

2. Extrae el ZIP sobre el directorio `plataforma_control_mvp` y sustituye únicamente los archivos de código; el ZIP no incluye `.env` ni contraseñas. No recrees los usuarios ni las conexiones.
3. En Git Bash, situado en la carpeta que contiene `docker-compose.yml`, ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Opcional: configura SMTP y reinicia `api` y `worker` con el comando anterior. Abre **Configuración → Mi cuenta → Notificaciones por correo**.
5. Para ver incidencias de envío consulta `docker compose logs --tail=100 worker`. No se escriben credenciales ni contenido de los correos en estos logs.

**No ejecutes `docker compose down -v`**: eliminarías los datos del volumen de PostgreSQL. `Base.metadata.create_all()` crea **dos tablas nuevas** (`notification_preferences`, `notification_deliveries`) sin alterar las tablas anteriores; sigue pendiente incorporar migraciones versionadas con Alembic antes de explotación a gran escala.

## Pruebas y límites

- La suite del backend cubre permisos, validación de correo, activación de alertas, cola idempotente, cancelación de pendientes, límites de prueba, reintentos, horario Europe/Madrid, días y semanas. **Ningún test envía correos reales**.
- Las preferencias no verifican automáticamente la propiedad del buzón. Utiliza únicamente destinos empresariales autorizados, porque aunque solo sea lectura Odoo los resúmenes son información sensible.
- La plataforma necesita un SMTP con TLS configurado para hacer la entrega real y **no se ha probado contra el servidor de correo de tu empresa**.
- No se han introducido notificaciones push ni envío masivo. Los resúmenes diarios son una fotografía de los últimos datos disponibles; no reconstruyen históricamente las transiciones de etapa ni prometen indicadores contables sin validar.

---

# Plataforma de Control — Fase 3 / v0.3.1

## Corrección v0.3.1 (20/10/2026): análisis temporal y orden de paneles

Esta es una **actualización correctiva de la Fase 3**, compatible con la v0.3.0. No modifica la base de datos, conexiones Odoo, contraseñas, reglas de alertas, métricas ni sincronización.

- **Evita resultados temporales acumulados/antiguos:** el resultado visible se valida frente a la identidad exacta de tarjeta, tipo, snapshot de sincronización, fechas, modo de comparación y canal. Al cambiar cualquiera de esas dimensiones, los datos anteriores dejan de renderizarse inmediatamente; las peticiones anteriores se cancelan y sus respuestas tardías se ignoran. Cada tarjeta conserva únicamente la respuesta de la consulta actual, sin recargar el navegador.
- **Orden visual:** primero los indicadores y gráficos o tabla del **Acumulado global**, después **Análisis temporal** (en tarjetas E-Commerce y Trabajo remoto), y finalmente **Alertas personalizadas**. Los controles de Instalaciones mantienen su tabla y avisos; no se inventa un historial temporal de etapas.
- **Pruebas:** 24 del backend y 5 pruebas adicionales del comportamiento de identificación/orden de la vista temporal. Sintaxis TSX revisada. No ha sido posible hacer aquí `next build` porque no hay acceso a las dependencias de npm; deberá compilarse con Docker.

### Actualizar desde v0.3.0

1. Guarda una copia de seguridad de tu carpeta y **conserva el `.env` existente**.
2. Descomprime `Plataforma_de_Control_Fase3_v0.3.1.zip` sobre tu directorio actual `plataforma_control_mvp`, **sin crear una carpeta anidada adicional**; reemplaza los archivos del código.
3. En Git Bash, desde el directorio con `docker-compose.yml`:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Recarga la página **normalmente una vez** tras desplegar la versión nueva. Después, al cambiar de tarjeta o de fechas, **ya no debería ser necesario Ctrl+F5**.

**No ejecutar `docker compose down -v` ni `scripts/init_env.py`.** No hace falta recrear tarjetas, usuarios ni resincronizar Odoo por esta corrección.

### Pruebas de regresión manual en el navegador

- Abrir una tarjeta de E-Commerce, cambiar fechas, canal y comparación varias veces: debe verse **una sola** sección de análisis con la última selección.
- Cambiar a otra tarjeta mientras carga la primera: no debe verse contenido ni errores de la tarjeta anterior. Volver a la primera y verificar que inicia limpia.
- Sincronizar una tarjeta y comprobar que su consulta temporal se actualiza al cambiar el snapshot.
- Comprobar el orden: **Global → Análisis temporal → Alertas**.

---

# Plataforma de Control — Fase 3 / v0.3.0

Esta entrega continúa la **v0.2.0** y añade **alertas configurables**, una **bandeja global de avisos** y **exportación CSV** de los agregados que la plataforma ya guarda. No incluye escritura en Odoo, reconstrucción de estados históricos, rentabilidad no verificada ni envíos automáticos de correos o notificaciones externas.

## Novedades de esta fase

### Alertas por tarjeta

Dentro de cualquier control con datos sincronizados verás la sección **Alertas personalizadas**. Elige el indicador, comparador (`>`, `≥`, `<`, `≤`), umbral numérico y nivel informativo/atención/importante. Ejemplos: avisar cuando los pedidos web cancelados sean mayores que 0, o cuando existan referencias con conflictos analíticos en Instalaciones.

- **No se crean reglas automáticamente**: cada usuario decide qué observar, sin asumir que cero ventas web sea una incidencia antes de lanzar la tienda.
- Las reglas se evalúan **al crear la regla** (sobre el último snapshot disponible) y **cada vez que el worker sincroniza**. Respetan el intervalo de sincronización existente (15 minutos por defecto).
- Solo se evalúan métricas numéricas expresamente autorizadas y **snapshots completos**. Un snapshot parcial no puede abrir ni resolver eventos.
- Un aviso se crea **una vez por transición** a condición cumplida, evitando duplicar cada sincronización. Al dejar de cumplirse, se cierra automáticamente, pero permanece en el historial de la tarjeta.
- **Marcar «visto» no resuelve** el aviso: únicamente registra que el usuario lo ha revisado. Si la condición continúa, seguirá activo en la bandeja.
- Los conflictos de imputación son **recuentos diagnósticos de referencias**, no importes ni costes verificados; otras métricas marcadas «provisional» no se usan para avisos.
- Cada usuario solo ve sus reglas y eventos. Hasta **20 reglas por tarjeta**; la API devuelve hasta 100 eventos recientes por tarjeta y hasta 100 avisos activos por la bandeja. El total pendiente del encabezado cuenta todos los avisos activos sin revisar.
- Esta fase ofrece **avisos dentro de la aplicación**, no push ni correos programados. La app debe abrirse para verlos; el worker sí los registra automáticamente al sincronizar.

### Bandeja global

La navegación incluye **Avisos**, con el total de condiciones activas sin revisar y accesos a cada control implicado. Las alertas resueltas se consultan desde el historial de la tarjeta correspondiente. No hay jerarquías ni bandeja compartida entre usuarios.

### Exportar CSV

Dentro de cada tarjeta hay un botón **Exportar CSV**. La exportación es UTF-8 con BOM y separador `;`, compatible con la configuración habitual de Excel en España:

| Control | Filas exportadas | Semántica |
|---|---|---|
| E-Commerce | Agregados por día, canal web/manual y moneda | Pedidos y valor sin impuestos; **NO** facturación/cobros |
| Instalaciones | Proyecto **activo**, etapa, partes, horas candidatas, compras comprometidas separadas por divisa, avisos de imputación | **NO** margen ni costes realizados |
| Trabajo remoto | Agregados por día: partes y horas candidatas | **NO** evaluación de productividad individual |

La exportación utiliza el **último snapshot guardado**, sin acceder de nuevo a Odoo; **no aplica los filtros temporales que estén elegidos visualmente**, ni exporta clientes, empleados o facturas individuales. Si E-Commerce/Trabajo remoto conserva un snapshot antiguo sin agregados diarios, el endpoint devuelve **409** y hay que pulsar **Sincronizar**. Las celdas de texto se protegen frente a fórmulas CSV, y el archivo indica si la extracción fue parcial.

## Actualización desde v0.2.0, sin perder datos

1. **Haz copia de seguridad** de la carpeta y del `.env` original (conservando `ENCRYPTION_KEY`). Con Docker iniciado, puedes guardar PostgreSQL desde Git Bash:

   ```bash
   docker compose exec -T db pg_dump -U control -d control > respaldo_control_antes_fase3.sql
   ```

2. Descomprime `Plataforma_de_Control_Fase3_v0.3.0.zip` sobre la carpeta actual **`plataforma_control_mvp`**, sustituyendo los ficheros del código. **El ZIP no incluye `.env`, datos de PostgreSQL ni claves.**
3. En Git Bash, desde la carpeta que contiene `docker-compose.yml`, ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Abre `http://localhost:3000` (o tu URL HTTPS actual). Tus usuarios, conexiones, controles y snapshots deben permanecer. Las tablas nuevas (`alert_rules`, `alert_events`) se crean automáticamente en PostgreSQL durante el arranque de la API/worker, sin modificar las tablas existentes. **No se requiere una resincronización especial para instalar esta fase**, pero conviene sincronizar para obtener datos recientes antes de definir umbrales.
5. Si falla el arranque, revisa:

   ```bash
   docker compose logs --tail=100 web api worker db
   ```

**No ejecutes `docker compose down -v`** y **no vuelvas a ejecutar `scripts/init_env.py`** sobre tu instalación actual. Eso evitará perder el volumen de datos o reemplazar la clave de cifrado. No cambies el `.env` salvo que quieras modificar parámetros operativos que ya tuvieras configurados.

## Verificación y límites

- **24 pruebas automatizadas de backend superadas**: permisos, CSRF, alertas, deduplicación, resolución, historial, datos incompletos, bandeja propia, exportación e integración con las reglas anteriores.
- Los componentes TSX modificados superaron comprobación de **sintaxis**, no de tipado integral. La descarga de dependencias npm falla en este entorno por `EAI_AGAIN`, por lo que **no se certifica aquí `next build` ni el arranque de Docker**. La compilación final debe realizarse con `docker compose up --build -d` en tu equipo.
- Se usa `Base.metadata.create_all()` para las **dos tablas nuevas**; no se ha añadido Alembic. Esto es una evolución aditiva válida para esta entrega, **no un sustituto de migraciones versionadas** en una aplicación de producción.
- No enviar la aplicación a Internet sin HTTPS, cookies seguras, usuarios Odoo de mínimo privilegio y una revisión adicional de endurecimiento operativo. La cuenta privada, aunque solo consulte datos, puede exponer información empresarial.

---

## Funciones y cambios de versiones anteriores

# Plataforma de Control — Fase 2 / v0.2.0

Continuación **compatible** con el MVP v0.1.2 y con el esquema de PostgreSQL existente. Esta versión implementa un **motor temporal de consulta y comparativas** para E-Commerce y Trabajo remoto, además de un resumen de proyectos activos por etapa. Se mantiene la lectura XML-RPC estricta, el aislamiento entre usuarios y el bloqueo de rentabilidad sin conciliación.

## Cambios principales de la Fase 2

- **E-Commerce:** nuevos agregados diarios persistidos en cada snapshot por `sale.order.date_order`, canal `is_ecommerce` y moneda. Filtra pedidos de ambos canales o por separado, con indicadores de pedidos totales, confirmados según estado actual y cancelados; valor sin impuestos **separado por moneda**, sin contabilizarlo como factura ni cobro. No es una reconstrucción histórica de cambios de estado.
- **Trabajo remoto:** agrega diariamente partes de horas **que tengan empleado** por `account.analytic.line.date`; indicadores de partes y de `unit_amount` como horas **candidatas**, manteniendo separadas las asignaciones de tareas.
- **Comparativas:** selector de últimos 30 días, este mes, mes anterior, este año o fechas personalizadas (máximo 1096 días); comparar con período inmediatamente anterior de **igual duración**, año anterior anclado al mismo inicio e igual duración o desactivar comparación. Cuando la base previa es cero y el valor actual es positivo, no se inventa un porcentaje de crecimiento.
- **Instalaciones:** recuento por etapa del Kanban con botones de filtro; únicamente proyectos `active=True`. Es una **fotografía actual**, no un historial de transiciones ni porcentaje de obra terminada.
- **Estructura:** nuevo endpoint privado `GET /api/v1/controls/{id}/period?start=YYYY-MM-DD&end=YYYY-MM-DD&compare=previous|year|none&channel=all|web|manual`. Solo lee un snapshot existente de la tarjeta del usuario autenticado: **no ejecuta consultas arbitrarias contra Odoo**.
- **Sin migración:** no cambia tablas de PostgreSQL, credenciales ni `.env`. El nuevo worker añade `daily` / `period_schema` a los snapshots de los dos controles temporales. Los snapshots antiguos permanecen accesibles, pero la pantalla temporal solicita una sincronización nueva.

### Actualizar desde v0.1.2 en Windows con Git Bash

1. **Haz una copia de seguridad** de la carpeta y del archivo `.env`, conservando especialmente `ENCRYPTION_KEY`. Para realizar una copia de la base de datos desde la carpeta raíz del proyecto, con los contenedores iniciados:

   ```bash
   docker compose exec -T db pg_dump -U control -d control > respaldo_control_antes_fase2.sql
   ```

2. Descomprime el ZIP nuevo **sobre la carpeta existente** `plataforma_control_mvp`, sustituyendo código fuente. El paquete no contiene `.env` ni el volumen de PostgreSQL.
3. Reconstruye los servicios:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. En las tarjetas de **E-Commerce** y **Trabajo remoto**, pulsa **Sincronizar** una vez. Espera a que finalice y entra en la tarjeta; aparecerán los filtros de período y comparación. En Instalaciones verás el recuento por etapas con filtro rápido.
5. Si algo falla:

   ```bash
   docker compose logs --tail=100 web api worker
   ```

**No ejecutes** `docker compose down -v`: eliminaría el volumen de datos. No necesitas recrear conexiones Odoo, controles o usuarios.

### Estado de pruebas y límites

- **16 pruebas automatizadas del backend superadas**, incluyendo consulta temporal, intervalos, divisas, variación sin base, fechas bisiestas, autenticación, aislamiento entre usuarios y regresiones del MVP.
- Los cuatro archivos TypeScript/TSX afectados no presentan errores de **sintaxis** al pasarlos por el compilador TypeScript en modo de transpilación.
- **No se ha podido ejecutar un `next build` ni un Docker Compose completo** en este entorno (la descarga de dependencias npm no concluyó). El build final y las conexiones reales Odoo siguen pendientes de comprobar en tu equipo.
- Las fechas de pedido corresponden a `date_order` **tal y como Odoo lo entrega**; no son sellos de confirmación. Los estados mostrados son los actuales del registro, incluso al filtrar por fechas antiguas. Las líneas sin fechas válidas se excluyen solo del análisis temporal y se advierten. Se usan datos según el contexto de compañía autorizado y el límite de extracción.
- Los proyectos de Instalaciones tienen etapas actuales; **no** se muestran temporalmente como si fueran históricos. Para medir transiciones reales habría que guardar eventos o snapshots de cambios. No se habilitan márgenes ni rentabilidad de instalaciones.
- Las gráficas usan agregados diarios y no guardan información personal ni registros individuales de Odoo en la base de datos.

---

## Referencia de versiones anteriores

# Plataforma de Control — Fase 1 / MVP ejecutable 0.1.2

Primer desarrollo de una aplicación web independiente de Odoo 18 Community, basada en la **especificación técnica Fase 0 v1.0**. Proyecto desplegable con Docker Compose, API FastAPI, base de datos PostgreSQL, worker separado y frontend Next.js/React/TypeScript (Next.js 16.4.1 y React 19.3.1, actualizados por avisos de seguridad de octubre de 2026). El backend realiza **solo lecturas XML-RPC** sobre un conjunto fijo de modelos y métodos.

**Estado:** MVP técnico, NO preparado para producción abierta a Internet. El backend dispone de pruebas automatizadas; el build de Next.js se completó según el log aportado, pero el funcionamiento integral de los contenedores debe verificarse en tu equipo. No se ha accedido a las instancias Odoo del usuario ni se han hecho modificaciones en ellas.

## Corrección v0.1.1 (19/10/2026)

En el primer despliegue, `next build` terminó correctamente, pero la imagen `web` falló en la última etapa por el comando `COPY --from=build /app/public ./public`: el frontend no incluye un directorio `public/`. Se ha **eliminado esa instrucción** del Dockerfile. No requiere cambios en la base de datos ni recrear el volumen PostgreSQL.

Si ya descomprimiste la v0.1.0 y quieres conservar esa carpeta, en Git Bash, dentro del directorio raíz del proyecto, puedes aplicar la misma corrección **sin descargar de nuevo**:

```bash
sed -i '/COPY --from=build \/app\/public \.\/public/d' frontend/Dockerfile
docker compose up --build -d
docker compose ps
docker compose exec api python -m app.create_user
```

Comprueba el Dockerfile si `sed` informa algún error. **No uses `docker compose down -v`**, ya que `-v` eliminaría el volumen de PostgreSQL. Si el servicio `api` no está iniciado, ejecuta `docker compose logs --tail=80 api db`.


## Cambios de la v0.1.2 (19/10/2026)

- **Instalaciones:** usa el campo real `project.project.stage_id` (etapa Kanban Odoo) para la columna **Etapa**, con filtro desplegable por etapa (incluye «Todas las etapas»). Las etapas **no** son un porcentaje físico de obra.
- **Archivados excluidos:** lee solo proyectos con `active=True`, sin `active_test=False`. Las líneas y pedidos atribuidos a proyectos archivados no se agregan a los totales; se elimina la tarjeta de «Histórico archivado». La tabla omite los proyectos archivados incluso si se muestra temporalmente un snapshot antiguo. No se borran registros en Odoo ni en PostgreSQL.
- **Divisas reales:** obtiene el símbolo de moneda mediante lectura de `res.currency.symbol`. En tu base Odoo, el euro debe mostrarse como `€`, sin que se enseñe el ID 125. No se asume que la moneda 125 sea siempre euro en otras bases. Si no se puede resolver, aparece «Divisa no disponible» o «Actualiza datos», nunca una moneda inventada.
- **Ancho ajustable de Proyecto:** arrastra el borde derecho del encabezado «Proyecto». El ancho queda guardado localmente en el navegador, y los nombres largos se muestran con puntos suspensivos y el nombre completo al pasar el ratón.
- **Login flexible:** el nombre de usuario acepta alias, DNI o email y la contraseña puede tener cualquier longitud entre 1 y 200 caracteres. Continúan el código de invitación, las sesiones, el hashing de contraseña Argon2, la protección CSRF, los permisos por usuario y la lectura exclusiva de Odoo. Una contraseña muy débil sigue implicando riesgo de acceso a datos empresariales.

### Actualización de la instalación existente (manteniendo datos)

1. **Guarda una copia de tu `.env` actual.** No ejecutes `scripts/init_env.py` sobre el proyecto existente; los secretos y la clave de cifrado deben conservarse.
2. Descomprime este ZIP sobre tu directorio `plataforma_control_mvp` existente, sustituyendo los archivos de código. El ZIP no incluye `.env`, bases de datos ni contraseñas.
3. En Git Bash, dentro de la carpeta raíz con `docker-compose.yml`:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Abre la plataforma y **pulsa «Sincronizar» en cada control E-Commerce e Instalaciones**. Los snapshots anteriores seguirán reflejando las reglas viejas hasta que el worker termine. Comprueba la actualización mediante `docker compose logs --tail=100 worker` si es necesario.
5. Crea nuevas cuentas mediante `docker compose exec api python -m app.create_user` o usando el formulario de invitación. **No hace falta migrar PostgreSQL**: la columna interna de la BD conserva el nombre `email` por compatibilidad, pero almacena un nombre de usuario arbitrario. Las cuentas previas conservan sus nombres de acceso originales.

**No ejecutes `docker compose down -v`** para actualizar: `-v` eliminaría el volumen de PostgreSQL. Conserva también la clave `ENCRYPTION_KEY` del `.env` existente.

**Pruebas realizadas:** 10 pruebas unitarias/API del backend superadas y sintaxis TS/TSX de los tres ficheros modificados validada. No fue posible instalar dependencias del frontend por timeout de red en el entorno de trabajo, ni ejecutar Docker Compose aquí: la compilación de producción en Docker queda pendiente en tu equipo.

## Puesta en marcha en Windows (Git Bash, con Docker Desktop)

En el directorio raíz que contiene `docker-compose.yml`:

```bash
python3 scripts/init_env.py
docker compose up --build -d
docker compose exec api python -m app.create_user
```

El último comando pide **usuario (alias, DNI o correo)**, nombre visible y contraseña de la plataforma. Se permite cualquier contraseña no vacía hasta 200 caracteres; sigue almacenándose mediante Argon2. Los usuarios anteriores pueden seguir entrando con el correo que ya tenían registrado. Después abre **http://localhost:3000** y entra con ese usuario. Para comprobar los servicios:

```bash
docker compose ps
docker compose logs -f api worker
docker compose down  # conserva PostgreSQL y los datos
```

`python3 scripts/init_env.py` crea automáticamente un archivo `.env` con secretos aleatorios (no imprime sus valores). Mantén **un backup seguro de `.env`**, en especial `ENCRYPTION_KEY`: cambiar esa clave hará imposible descifrar las contraseñas de conexiones guardadas. Haz copias del volumen PostgreSQL por separado.

### Conexiones Odoo de tu escenario

| Control | Servidor HTTP identificado en pruebas | Base de datos | Usuario utilizado para auditar |
|---|---|---|---|
| E-Commerce | `http://141.253.197.145:8069` | `odoo0` | `admin` |
| Instalaciones | `http://141.253.197.145:8070` | `odoo1` | `admin` |

**Muy importante:** esas URLs usan HTTP sobre una IP pública, por tanto las credenciales y los datos viajarían sin cifrar si conectamos directamente. Por seguridad, el MVP **rechaza HTTP por defecto** (`ALLOW_INSECURE_ODOO_HTTP=false`). Prepara un endpoint HTTPS válido, proxy inverso TLS o VPN/túnel seguro y configura la URL accesible **desde el contenedor worker**. Actualiza `ALLOWED_ODOO_HOSTS` con el nombre/IP permitido (separado por comas). No actives HTTP por Internet simplemente para que conecte. Si, exclusivamente en red privada protegida, decides autorizarlo técnicamente: `ALLOW_INSECURE_ODOO_HTTP=true` y reinicia `api` y `worker`; el riesgo de transporte es responsabilidad del despliegue. Una IP pública sin VPN **no** se considera segura.

Es preferible crear **usuarios Odoo dedicados de solo lectura**, no usar `admin`. La aplicación impide escribir mediante código incluso aunque se conecte con una cuenta que tenga permisos, pero el principio de mínimos privilegios añade defensa en profundidad.

### Crear tarjetas

1. Abre **Conexiones** → **Añadir conexión**. Configura URL protegida, BD, login y contraseña. Prueba la conexión: el sistema devuelve compañías accesibles.
2. Abre **Resumen** → **Nuevo control**. Elige el tipo (`E-Commerce`, `Instalaciones`, `Trabajo remoto`), una conexión y opcionalmente el **ID real de la compañía Odoo**.
3. Crear la tarjeta encola una sincronización. El worker la procesa y actualiza el panel; después sincroniza periódicamente (por defecto 15 minutos). Los errores aparecen como estado; revisa los logs sin secretos.

**Identidad de compañías:** sin indicar compañía explícita, se usa la compañía predeterminada del usuario Odoo; los modelos con campo `company_id` aplican un dominio de compañía además de contexto. No se fusionan registros entre bases Odoo.

## Controles implementados

### E-Commerce

- `sale.order.is_ecommerce=True` identifica web y `False` manual. No se utiliza `x_comentarios` ni `website_id`.
- `state='sale'` delimita pedidos confirmados; también se cuentan cancelados y todos los estados.
- Serie mensual **por `date_order`**, que **no** demuestra la fecha exacta de confirmación.
- Suma `amount_untaxed` para pedidos confirmados, *separada por moneda ID*. Se presenta explícitamente como **valor de pedidos**, no como ingreso facturado ni cobro.
- La auditoría EC-04 previa acreditó **0 web y 8.787 manuales** en el corte 2026-10-19; **la app NO precarga ni inventa esas cifras**, mostrará lo que consulte después de conectar.

### Instalaciones eléctricas

- Cuenta proyectos activos y archivados usando `project.project` + `active_test=False`.
- Resumen por proyecto con **nombre, ID, cuenta analítica** y número de líneas analíticas relacionadas.
- Suma **compromisos de compra confirmados** (`purchase.order` en estados `purchase`/`done`, importe sin impuestos, por moneda), sin llamarlos gasto realizado.
- Presenta `unit_amount` de líneas analíticas con empleado como **horas candidatas** (requiere confirmar unidad/semántica).
- Contrasta la distribución analítica de las líneas de compra frente al `purchase.order.project_id`; avisa sobre contradicciones y repartos multicuenta. **No utiliza esas líneas para calcular automáticamente un coste.**
- **No** calcula facturación, coste de proveedor, margen, beneficio, % de avance ni rentabilidad. En la última auditoría, la línea compra **45884** tenía imputación contradictoria en el proyecto 666 y requiere contraste funcional.
- La conciliación anterior identificó 210 proyectos activos, 692 incluyendo archivados y resolvió 285 IDs históricos. Los recuentos actuales pueden cambiar.

### Trabajo remoto (esqueleto funcional básico)

- Tareas asignadas/visibles por `project.task`, filtrables por `user_ids`.
- Partes de horas de `account.analytic.line`, filtrables **por `employee_id` distinto del usuario asignado a la tarea**.
- Horas con `unit_amount` etiquetadas como candidatas. La auditoría REM-01 y definición final de Kanban están pendientes.
- No se generan rankings de personas ni se supone que un responsable haya realizado todas las horas de sus tareas.

## Arquitectura, seguridad y limitaciones

```
Navegador → Next.js (http://localhost:3000)
                └── proxy de /api/v1 → FastAPI interno
                                          ├── PostgreSQL (usuarios, fuentes, tarjetas, snapshots)
                                          └── Worker (cola persistida como sync_jobs)
                                                 └── XML-RPC READ-ONLY → Odoo 18
```

- La lista blanca de métodos XML-RPC es `authenticate` (servicio common), y en el servicio object exclusivamente `fields_get`, `search`, `search_read`, `read`, `search_count`. No existe ruta de ejecución arbitraria sobre Odoo.
- Cifrado Fernet de credenciales Odoo en PostgreSQL, hashing Argon2id de contraseña de plataforma. Cookie de sesión HttpOnly, SameSite strict y token CSRF en operaciones autenticadas que modifican la plataforma.
- Por defecto la interfaz se publica únicamente en `127.0.0.1:3000`; DB, API y worker solo en la red Docker. Para exponerlo a usuarios remotos, añade un proxy HTTPS y configura `SESSION_COOKIE_SECURE=true` antes de su publicación.
- Registro público **deshabilitado**: añade usuarios desde `docker compose exec api python -m app.create_user`. Opcionalmente activa registro mediante código de invitación con `SIGNUP_INVITE_CODE` en `.env` (los usuarios necesitan ese código).
- Cada conexión, tarjeta y snapshot está asociado al propietario. Los controles no comparten claves ni datos entre cuentas.
- Actualmente la sincronización es por **captura completa paginada y reemplazo lógico del estado agregado**, no extracción incremental ni facturación reconstruida. Se conservan hasta **60 snapshots** por tarjeta (no se reconstruyen métricas históricas a partir de un estado actual).
- Si la fuente tiene más de `MAX_SYNC_RECORDS` por modelo, el resultado se marca **incompleto**; no se debe interpretar como total certificado.
- El worker automatiza sincronización cada 15 minutos (variable configurable), pero únicamente con *un proceso worker* en esta versión. Faltan reintentos exponenciales, recuperación automática de jobs interrumpidos, migraciones Alembic, logs de auditoría avanzados, backups automáticos, límites de peticiones de login y pruebas E2E del frontend.
- La autenticación Odoo usa TLS si configuras una URL HTTPS. Validación de hosts por lista blanca y esquema por seguridad SSRF. La lista solo la configura el administrador del servidor.
- No se ha probado una conexión real desde este paquete contra tus instancias: los JSON aportados se usaron para establecer reglas, no como prueba de arranque final.

## Pruebas

```bash
cd backend
PYTHONPATH=. python -m pytest -q tests
```

Se incluyen pruebas para segmentación web/manual, analíticas multicuenta, proyectos archivados/conflictos, separación entre tarea y autoría de horas, restricciones URL, autenticación/CSRF y aislamiento de usuario. Se han ejecutado localmente y pasado **6 pruebas**.

En el log de ejecución del 19/10/2026, el frontend **compiló y pasó TypeScript correctamente**. Docker falló después al intentar copiar un directorio `/app/public` inexistente; esta versión corrige el Dockerfile eliminando esa copia innecesaria. **No se ha podido comprobar aquí un arranque completo de Docker Compose**, por lo que deberás ejecutarlo antes de considerar el MVP desplegado.

## Próximas mejoras después de validar el arranque

1. Ajustar series/filtros temporalmente, comprobación de moneda y consolidación por periodo.
2. Resolver línea 45884 y validar coste laboral, reparto analítico, facturas y abonos de cliente para rentabilidad.
3. REM-01 con tareas compartidas, estados Kanban y horas de distintos empleados.
4. Migraciones Alembic, hardening de producción y pruebas end-to-end de interfaz.

**Nomenclatura del proyecto:** `Plataforma de Control — MVP v0.1.0`, no equivale a la versión 1.0 de la especificación de Fase 0.

## Corrección de compilación v1.0.1

Esta versión corrige el conflicto de dependencias Python que impedía construir las imágenes `api` y `worker` de v1.0.0: `pywebpush==2.5.0` necesita `cryptography>=47.0.0`, por lo que se fija `cryptography==50.0.2`. Consulta `CORRECCION_DOCKER_v1.0.1.md`. No cambia modelos ni requiere migraciones.


## Corrección de compilación del frontend v1.0.2

Se corrige el error TS2322 de `frontend/components/CalendarMobileTools.tsx`
originado al pasar un `Uint8Array<ArrayBufferLike>` a `pushManager.subscribe`.
La función de conversión de clave VAPID ahora devuelve un `ArrayBuffer` concreto,
compatible con `BufferSource`. Se mantiene la corrección Python de v1.0.1.
Consulta `CORRECCION_FRONTEND_DOCKER_v1.0.2.md`. No hay cambios en la base de datos.
