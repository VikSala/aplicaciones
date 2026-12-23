# Integración de Calendarios v0.9.1 sobre plataforma_control_mvp.7z

## Fuentes de esta integración
- **Base definitiva:** `plataforma_control_mvp.7z`, aportada por el usuario como última instalación previa al módulo de calendarios.
- **Novedad:** `plataforma_control_v0.9.0_calendarios_propios.zip` (API, tablas, pantallas y pruebas del módulo calendarios).

## Conservado expresamente de la base .7z
- Todos los módulos de Odoo, sincronización incremental, históricos y E-Commerce optimizado, sin cambios funcionales.
- La regla global original `select:not([multiple]):not([size])` con flecha SVG y `padding-right: 38px !important`.
- Los atributos `id` y `name` de la última revisión en los formularios existentes.
- La prueba `frontend/tests/select_ui_fix.test.cjs` y el documento `CORRECCION_SELECTS_v0.8.2.md`.
- `.env.example`, README y el resto de scripts/configuraciones del paquete .7z.

## Incorporado del módulo Calendarios
- Nuevos modelos de empresas, calendarios, permisos, citas, auditorías y asociaciones Odoo opcionales.
- API REST de calendarios independiente de Odoo, incluyendo disponibilidad y protección de solapamientos.
- Interfaz de calendario en menú principal, agenda global y URL privada directa `/calendarios/{id}`.
- Vistas mensual, semanal, diaria y agenda; repetición simple, recordatorios visibles y controles básicos de acceso.
- Pruebas backend y frontend de calendarios.

## Instalación y cautelas
1. **No instalar sobre producción sin hacer copia de seguridad de PostgreSQL y del archivo .env.**
2. No se incluyen ni `.env` ni `control.db`: usa los datos y credenciales existentes de tu instalación.
3. Sustituye el código, reconstruye contenedores con `docker compose up --build -d`.
4. Al arrancar el backend se crean automáticamente las tablas nuevas de calendarios mediante el mecanismo `Base.metadata.create_all()` existente: no hay Alembic ni migraciones del esquema actual.
5. Comprueba manualmente la página de informes, todos los selectores, las 3 tarjetas existentes, la creación de calendarios y su acceso desde móvil.
6. Verifica la autorización de lectores, editores y propietarios, y prueba una cita solapada.

### Alcance
Los enlaces de calendarios NO autorizan acceso por sí solos; requieren sesión. No hay sincronización Google/Apple/Odoo ni envío automático de avisos. La API de calendarios todavía no habilita claves específicas para IA telefónica.
