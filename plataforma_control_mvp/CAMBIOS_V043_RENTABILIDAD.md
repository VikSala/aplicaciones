# v0.4.3 — Rentabilidad de Odoo en la ficha del proyecto

## Novedad

Al pulsar el nombre de un proyecto activo de **Instalaciones**, la ficha conserva sus datos operativos y fechas, pero sustituye **Compras comprometidas** por **Rentabilidad**:

- Ingresos por concepto + ingresos totales.
- Costes por concepto + coste total.
- Resultado final de ingresos más costes, con porcentaje cuando el denominador es válido.
- Columnas **Previsto**, **A facturar** y **Facturado**. En costes, las dos últimas expresan los importes pendientes y contabilizados de proveedor/partes, tal como los distribuye Odoo. Los costes normalmente son negativos.
- Importes con la moneda del proyecto resuelta por `res.currency`.

**Origen de los valores:** método estándar de solo lectura `project.project.get_panel_data()` del Odoo 18 conectado. Se consulta al **abrir la ventana**, no durante el lote de sincronización. Se interpreta `expected = pending + posted` según las columnas que facilita Odoo; los totales de cada sección son los *totales devueltos por Odoo*, sin volver a sumar ventas o compras locales. No se contabiliza dos veces una factura ni se reconstruye la lógica de negocio de Odoo.

Esta nueva vista **no añade un KPI global de rentabilidad ni inventa datos que no devuelve el tablero**. Cuando Odoo no permite mostrarlo, se informa sin sustituir el dato por un margen cero. Los enlaces al tablero Odoo siguen funcionando.

## Seguridad

- La API `GET /api/v1/controls/{control_id}/projects/{project_id}/profitability` necesita una sesión de usuario de Plataforma de Control. Aísla la tarjeta por propietario y exige que sea de Instalaciones.
- El proyecto debe figurar activo en la última instantánea de esa tarjeta **y** Odoo confirma que es accesible/activo dentro de la compañía seleccionada.
- Las credenciales siguen cifradas en PostgreSQL y no se devuelven al navegador. Solo salen del backend etiquetas de concepto, valores, moneda y fuente. Los botones, enlaces de acción, IDs de documentos, permisos y demás datos internos de Odoo se descartan.
- `get_panel_data` es un método específico del tablero de Proyecto y se invoca a través de un lector acotado. **No se añade** a la lista blanca general de métodos XML-RPC; se conservan las prohibiciones de crear, escribir o borrar en Odoo.
- No hay nueva tabla de PostgreSQL ni migraciones.

## Actualización desde v0.4.2

1. Conserva una copia de tu `.env` y de la base PostgreSQL.
2. Extrae el ZIP completo y sustituye los archivos de `plataforma_control_mvp` sin duplicar directorios.
3. Desde esa carpeta, ejecuta:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Entra en **Instalaciones**, pulsa sobre el nombre de un proyecto y comprueba que aparece la tabla de rentabilidad; el botón *Ver tablero en Odoo* sigue disponible para contrastar los importes.

No hace falta resincronizar ni crear usuarios. **No ejecutes `docker compose down -v`.**

**Permisos y disponibilidad:** el usuario configurado para esa conexión Odoo debe poder leer el tablero y los datos de rentabilidad de Proyectos. Si el permiso es insuficiente, un módulo no devuelve los totales esperados o falla la petición, la ficha muestra un aviso y puede abrirse el tablero original. Los importes se consultan en directo y pueden cambiar respecto a la última sincronización de la tabla general.

## Pruebas

- Backend: `cd backend && python -m pytest -q` → **43 pruebas superadas** (incluyen cálculo desde totales reales simulados, exclusión de acciones sensibles, restricciones por usuario, tarjeta, compañía y archivado).
- Frontend: `cd frontend && npm test` → **18 pruebas superadas** (incluyen ausencia de arrastre entre tarjetas y cancelación de consultas al cerrar la ficha).
- TS/TSX: verificación de sintaxis de los componentes modificados con TypeScript.
- **Pendiente en tu entorno:** compilación completa Next.js y cotejar los importes reales del proyecto 616 contra el tablero de `optimaluz.com` (no se dispone de conexión autenticada a tu Odoo en este entorno). El intento de instalar dependencias npm de Next.js aquí no pudo completarse.
