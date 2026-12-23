# Plataforma de Control v1.0.2 — Corrección de compilación TypeScript

## Error diagnosticado

En `docker compose up --build -d`, las imágenes Python ya se construían,
pero `next build` fallaba en `components/CalendarMobileTools.tsx(81,32)`:

```text
TS2322: Type 'Uint8Array<ArrayBufferLike>' is not assignable
to type 'string | BufferSource | null | undefined'.
```

## Corrección

`fromBase64Url()` convierte la clave pública VAPID Base64 URL a un
**ArrayBuffer concreto**, y entrega ese buffer a `pushManager.subscribe`.
Así se elimina la ambigüedad `ArrayBufferLike` / `SharedArrayBuffer` de
TypeScript sin hacer casts no seguros y se mantiene el valor binario correcto.

Se conservan las dependencias Python compatibles corregidas en v1.0.1
(`cryptography==50.0.2` y `pywebpush==2.5.0`).

## Instalación

1. Haz copia de seguridad de PostgreSQL y conserva el `.env` de tu instalación.
2. Sustituye el código por el contenido de este paquete.
3. Ejecuta:

```bash
docker compose up --build -d
docker compose ps
```

Si aparece un error nuevo, guarda el log completo de la construcción.
Nunca uses `docker compose down -v` para actualizar: eliminaría los volúmenes.

## Validación

Se han ejecutado las pruebas frontend y una verificación del tipo DOM
con TypeScript. La construcción completa de Next.js y Docker debe
comprobarse en un entorno con dependencias npm accesibles.

No se han alterado modelos, tablas ni credenciales.
