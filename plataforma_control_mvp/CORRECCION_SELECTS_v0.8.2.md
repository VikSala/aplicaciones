# Corrección visual y avisos del formulario — v0.8.2

- Se conserva toda la funcionalidad del Bloque C v0.8.2, sin cambios de backend ni de datos.
- Se normalizan todos los desplegables simples con `appearance: none`, una flecha SVG decorativa coherente y espacio a la derecha para evitar el recorte en Chrome y distintos niveles de zoom.
- Se incorporan atributos `name` estables a los campos `select` e `input` que no tenían `name` ni `id`. El selector comercial existente conserva su `id`.
- No cambia el valor, la lógica, ni el comportamiento del filtro de canales.

Para actualizar, conservar `.env` y volúmenes de datos existentes, sustituir el código y ejecutar `docker compose up --build -d`. La comprobación visual final debe realizarse en el navegador real.
