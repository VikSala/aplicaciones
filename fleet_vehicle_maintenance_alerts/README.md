# Alertas de ITV y cambio de aceite (Odoo 18 Community)

Módulo: `fleet_vehicle_maintenance_alerts`.

## Instalación

1. Descomprimir el ZIP en un directorio de addons (debe quedar la carpeta `fleet_vehicle_maintenance_alerts`).
2. Reiniciar el servicio Odoo, actualizar la lista de aplicaciones e instalar **Flota - Alertas de ITV y cambio de aceite**.
3. Recargar el navegador para cargar los activos JavaScript nuevos.
4. Se necesita el módulo oficial `fleet`. No requiere módulo de correos ni acciones programadas.
5. Este desarrollo sustituye funcionalmente a `fleet_service_email_reminder` si lo instalaste antes: desinstala el antiguo si no deseas seguir utilizando sus recordatorios por correo.

## Uso

En Flota → Flota → Vehículos → abrir ficha, sección **Vehículo**, hay tres campos nuevos:

- **Próxima I.T.V.**: fecha prevista. La alerta aparece desde 15 días antes, el propio día y también después mientras no se cambie la fecha.
- **Cambio de aceite**: el valor del odómetro TOTAL objetivo (entero), en las mismas unidades que usa ese vehículo. Se dispara solo cuando el último odómetro es **estrictamente mayor** que el valor. Cero = sin objetivo.
- **Activar alertas**: elección personal de **cada usuario** para **ese vehículo** (desactivada por defecto). Dos usuarios pueden activarla para un mismo vehículo sin afectarse entre sí.

Los usuarios del grupo de Flota pueden marcar la casilla en los vehículos que tienen permiso para modificar.

## Popups

Con el cliente web abierto se comprueba al iniciar la sesión web (tras ~2 s) y cada minuto. Cuando alguna condición está cumplida, se abre un diálogo dentro de Odoo con modelo, matrícula y motivo(s). Si hay dos condiciones en el mismo vehículo, salen juntas en el mismo diálogo.

- **Apagar alerta** desmarca *Activar alertas* para el **usuario actual** en ese vehículo. La fecha y los kilómetros se conservan. Volver a marcar la casilla permite reactivar avisos.
- **Cerrar por ahora** o la `X` cierra el aviso solo durante esa sesión del navegador; aparecerá de nuevo al volver a cargar Odoo si la condición continúa cumplida. Los avisos de otros vehículos se muestran a continuación.

El diálogo solo puede abrirse **con Odoo abierto en el navegador**. Si el navegador estaba cerrado cuando la alerta venció, el mensaje aparecerá al entrar a Odoo. No hay notificaciones push fuera del navegador ni correos electrónicos.

## Seguridad

Las preferencias se almacenan en `fleet.vehicle.alert.preference`, con una restricción de unicidad (usuario, vehículo) y regla de registro que impide modificar las preferencias de otros usuarios. Las consultas respetan permisos y compañía de `fleet.vehicle`.

## Pruebas técnicas realizadas

- Sintaxis Python y estructura ZIP.
- XML bien formado y XPath contrastado con el formulario oficial de `fleet` 18.0.
- Reglas de negocio probadas para fecha a 15/16 días, fecha vencida, umbral estricto de odómetro, valor cero y ambas condiciones simultáneas.

No se ha realizado una instalación de integración sobre una instancia de Odoo 18; debe instalarse y probarse en un entorno de test antes de producción.
