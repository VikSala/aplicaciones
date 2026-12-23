# Bloque B — Sincronización e histórico (v0.7.0)

Se parte del Bloque A v0.6.0. **No se usa Alembic ni se ejecutan migraciones.**

## Incluido

1. **Incremental:** primera lectura completa; después se obtienen los IDs vigentes y se vuelven a leer únicamente altas y registros cuyo `write_date` es mayor o igual a la marca de agua previa. La igualdad es intencionada para evitar perder modificaciones en el mismo segundo. Los IDs se reconcilian en cada pasada, por lo que también se retiran del conjunto registros eliminados, archivados o que dejan de cumplir filtros/permisos.
2. **Lecturas compartidas:** si dos trabajos ya estaban en cola y utilizan *exactamente* la misma conexión Odoo, propietario, identidad autenticada, credenciales, compañías accesibles, compañía seleccionada, modelo, campos, dominio y contexto de archivados, el segundo reutiliza la lectura que el primero terminó. Una sincronización manual posterior vuelve a consultar Odoo. En PostgreSQL se serializan lecturas sobre la misma conexión para evitar carreras entre workers.
3. **Histórico útil:** se retienen todas las observaciones de las últimas 48 horas (con máximo 256), una por hora hasta 30 días y una por día hasta 365 días. La última observación siempre permanece. Es histórico de indicadores **observados** en sincronizaciones, no un histórico de eventos de Odoo. El endpoint privado `GET /api/v1/controls/{id}/history?days=30` devuelve únicamente los indicadores resumidos, y cada tarjeta incluye una gráfica seleccionable (7, 30, 90 y 365 días).
4. **Archivados/eliminaciones:** la reconciliación respeta los filtros y la opción `archived` de cada consulta original. Para instalaciones se siguen excluyendo proyectos archivados; las consultas que ya usaban `archived=True` conservan su semántica anterior.

## Compatibilidad y puesta en marcha

- Se mantienen sin alteraciones los usuarios, conexiones, tarjetas, reglas, avisos, sesiones y snapshots existentes. No se borran snapshots previos en la actualización; la política de retención se aplica a cada tarjeta cuando vuelva a sincronizar.
- Se incorpora **solo una tabla nueva**, `odoo_read_cache`, que crea automáticamente el `Base.metadata.create_all()` ya presente al iniciar el backend (el worker arranca cuando la API está lista, para evitar carreras al crear la tabla). **No requiere scripts de migración ni ALTER de tablas anteriores.** Contiene lecturas crudas de Odoo y solo debe ser accesible por la base de datos del servicio. No está expuesta por HTTP. Se limpian las entradas sin uso durante más de 7 días.
- Antes de actualizar, **copia de seguridad de PostgreSQL**. Conserva `.env`, credenciales y volúmenes. Sustituye los archivos de la aplicación y ejecuta `docker compose up --build -d` en el directorio con tu configuración actual. El ZIP no incluye `.env`.
- Los primeros trabajos después de instalar realizan lecturas completas y calientan la caché. Los siguientes trabajos pasan a incremental. Los filtros anteriores del Bloque A siguen funcionando.

## Precauciones y límites

- Si el modelo no permite leer `write_date`, la extracción de ese conjunto es completa, nunca se reutiliza una caché incorrecta.
- Si una lectura supera `MAX_SYNC_RECORDS`, se marca como incompleta con la semántica anterior, no se guarda una caché parcial. Un conjunto antes cacheado que excede el límite deja de reutilizarse.
- El sistema no sustituye un registro de auditoría de eventos: no puede recuperar cambios ocurridos y revertidos entre dos sincronizaciones, ni modificaciones retroactivas que Odoo no refleje correctamente en `write_date`. Eliminar/archivar se refleja en la próxima sincronización de la tarjeta, no se borra retroactivamente de su histórico observado.
- No se reutilizan datos entre conexiones separadas, aunque apunten a la misma URL, para no mezclar permisos ni credenciales. Esta decisión es conservadora.
- Las consultas de rentabilidad individual de proyectos siguen consultando directamente Odoo, sin caché, igual que en v0.6.0.
- El incremento de datos en PostgreSQL depende del número de registros, compañías, filtros y controles. Conviene vigilar el tamaño de `odoo_read_cache` y la frecuencia de sincronización. 

## Pruebas

`cd backend && python -m pytest -q`

`cd frontend && npm test`

Además de las pruebas existentes, se comprueban altas, cambios en `write_date` con igual segundo, archivados/eliminaciones, aislamiento por compañía y usuario, credenciales, extracciones incompletas, compartición de trabajos en cola, rollback por error, retención histórica, API privada y panel frontend.
