# Bug Assessment: varios modales de la consola no tienen la X de cerrar

- **Slug**: modales-sin-x-de-cerrar
- **Created**: 2026-12-07
- **Source**: ticket AU-6 del panel (2026-12-04): «poner la X en todos los modales». Decisión de Luis el 2026-12-07: la X en todos, como pide el ticket.
- **Verdict**: valid
- **Severity**: low

## Symptom

Casi todos los modales llevan la X arriba a la derecha (`DialogContent` la pinta por defecto). Algunos no:

- todas las confirmaciones (`ConfirmDialog` de `@nexus/ui`, en consola y panel);
- la clave de API recién creada;
- el fallo al conectar Instagram o Messenger;
- la paleta ⌘K, que solo enseñaba «Esc»;
- el velo de la ventana de Meta del alta de WhatsApp.

Quien no usa teclado tiene que adivinar que puede cerrar con Cancelar, Esc o el fondo.

## Suspected Code Paths

- `packages/ui/src/components/confirm-dialog.tsx`: `showCloseButton={false}` fijo.
- `apps/console/src/components/keys/keys-list.tsx`: `showCloseButton={false}` en la clave creada.
- `apps/console/src/components/channels/meta-social-connect.tsx`: `showCloseButton={false}` en el fallo.
- `packages/ui/src/components/command-palette.tsx`: `<Kbd>Esc</Kbd>` en lugar de un botón.
- `apps/console/src/components/channels/whatsapp-connect.tsx`: el velo (`MetaWindowVeil`) solo cancela con su botón de texto.

## Root Cause Hypothesis

No hay causa única. Cada sitio quitó la X por su cuenta para forzar una decisión explícita. Pero todos esos diálogos ya se cerraban con Escape y con el fondo, así que la X no abre ningún camino nuevo: solo hace visible el que ya existía.

## Proposed Remediation

- `ConfirmDialog`: X visible siempre, y hace lo mismo que Escape, también mientras se confirma. Bloquear el cierre durante la espera dejaría un diálogo sin salida si la acción tarda (es el síntoma de AU-5).
- Quitar `showCloseButton={false}` de la clave creada y del fallo de Meta. En la clave, cerrar equivale a «Ya la guardé».
- Paleta ⌘K: un botón X (`DialogPrimitive.Close`) con `title` «Cerrar (Esc)» y texto accesible.
- Velo de Meta: X `on-dark` que llama a la misma cancelación que su botón.
