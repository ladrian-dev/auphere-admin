/**
 * Spec 092 · lo más que puede pesar un archivo subido desde la consola.
 *
 * Las subidas van por Server Actions, y en Vercel una función no recibe
 * cuerpos de más de 4,5 MB: la petición se corta antes de llegar a la API, que
 * acepta 10 MB, y la persona ve un error genérico (2026-12-03, un PDF de 8,2 MB
 * en las fuentes del negocio). 4 MB deja margen para el resto del multipart.
 * Lo que pese más entra por enlace, que la API lee hasta 10 MB.
 */
export const CONSOLE_UPLOAD_MAX_BYTES = 4 * 1024 * 1024;

/** El tope de una subida: el que dice la API, sin pasar del que deja Vercel. */
export function uploadCap(apiMaxBytes: number): number {
  return Math.min(apiMaxBytes, CONSOLE_UPLOAD_MAX_BYTES);
}
