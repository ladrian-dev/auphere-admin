# Especificación: las subidas dicen su límite real y los enlaces se leen hasta 10 MB

**Rama**: `hotfix/092-subidas-y-enlaces` · **Creada**: 2026-12-03 · **Estado**: Hotfix P1, spec retroactiva (excepción §2 de `docs/spec-driven-development.md`)

**Entrada**: Andrés, 2026-12-03, con una grabación de la consola de producción: un PDF de 8,2 MB no se puede subir en las fuentes del negocio («ocurre un error en la plataforma»), y pegado como enlace dice que «supera los 10 MB». «Sí, hazlo», al arreglo corto.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | La lectura de enlaces (`knowledge_indexer.fetch_url` y el lector del negocio, `services/business/reader.py`), que descarga contenido público con su guarda SSRF. Solo cambia cuántos bytes deja descargar: de 5 a 10 MB, lo mismo que ya acepta una subida. No se abre ni se cierra ninguna ruta y el contrato OpenAPI no cambia. |
| **Garantías de aislamiento tocadas** | **Ninguna de las 7.** |
| **Nota de KB que la justifica** | Ninguna: hotfix. |
| **Qué se mide** | **Nada.** |

## Por qué

Dos límites que no eran los que dice la consola:

1. **Subir un archivo.** Las subidas de la consola van por Server Actions, que en Vercel son funciones con un tope de cuerpo de **4,5 MB** que no se puede subir. `next.config.ts` pone `bodySizeLimit: "11mb"`, la acción y la API comprueban 10 MB y los textos dicen 10 MB, pero en producción un archivo de más de 4,5 MB no llega a la API: Vercel corta la petición y la persona ve un error genérico. En local funciona, por eso no se había visto. El 2026-12-03, entre las 18:14 y las 18:22 UTC, no hay ninguna subida multipart en `/nexus/prod/api` para el cliente `demo-de-mantenimiento-y-reparacion`.
2. **Leer un enlace.** `MAX_URL_BYTES` era **5 MB**. El worker da `jobs.source_read.failed code=too_large` (17:34:55 y 18:20:49 UTC en `/nexus/prod/runner`), y la consola dice «pasa de 10 MB».

Afecta a las fuentes del negocio y al conocimiento (del agente, del cliente, del playbook y del constructor), que comparten esos límites y esos textos.

## Requisitos

### 1. Un enlace se lee hasta lo mismo que un archivo

1.1 WHEN se añade como fuente o como conocimiento un enlace de hasta 10 MB THEN el sistema DEBE leerlo.

1.2 WHEN el enlace pasa de 10 MB THEN la fuente DEBE quedar como «No se pudo leer: pasa de 10 MB».

### 2. La consola no deja salir lo que Vercel no deja pasar

2.1 WHEN alguien elige un archivo de más de 4 MB en cualquier subida de la consola THEN la consola DEBE avisar en la pantalla, sin enviarlo, aunque la API acepte 10 MB.

2.2 El aviso DEBE decir el límite real (4 MB) y el camino para lo que pesa más: pegar su enlace, que se lee hasta 10 MB.

2.3 Los textos que describen una subida DEBEN decir 4 MB para archivos y 10 MB para enlaces.

4 MB y no 4,5: deja margen para el resto del cuerpo multipart. La cifra vive en un solo sitio, `apps/console/src/lib/upload-limits.ts`.

## Fuera

- **Subir directo a S3 con URL firmada**, para que un archivo no pase por Vercel y los 10 MB (o más) valgan de verdad. Es el arreglo de fondo y lleva su propia spec.
- **Adjuntos del inbox** (`/api/lite/inbox/attachments/[id]`, Route Handler en Vercel): tienen el mismo tope de 4,5 MB, pero sus reglas son las de WhatsApp (JPEG/PNG hasta 5 MB, PDF hasta 16 MB) y cambiarlas es otra decisión. Entra en la spec de S3.
- Atrapar en el cliente el error de una Server Action que Vercel rechaza (hoy cae en el error genérico de la plataforma). Con el aviso previo ya no se llega ahí por tamaño.
