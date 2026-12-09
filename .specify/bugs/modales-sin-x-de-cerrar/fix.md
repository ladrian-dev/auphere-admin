# Bug Fix: varios modales de la consola no tienen la X de cerrar

- **Slug**: modales-sin-x-de-cerrar
- **Date**: 2026-12-07

## Changes

- `packages/ui/src/components/confirm-dialog.tsx`: deja de quitar la X. La X hace lo que Escape, también mientras se confirma. Un primer intento bloqueaba el cierre durante la espera y se descartó: con una acción lenta, el diálogo se quedaba sin salida.
- `packages/ui/src/components/command-palette.tsx`: `<Kbd>Esc</Kbd>` pasa a ser un botón `ghost` `icon-sm` con `XIcon`, `title` «Cerrar (Esc)» y `sr-only` con el texto de `useUiCopy().close`.
- `apps/console/src/components/keys/keys-list.tsx`: la clave creada vuelve a tener X.
- `apps/console/src/components/channels/meta-social-connect.tsx`: el fallo vuelve a tener X (mismo cambio que `cerrar-meta-en-instagram-dice-error`).
- `apps/console/src/components/channels/whatsapp-connect.tsx`: el velo de Meta lleva una X arriba a la derecha cuando se puede cancelar.

## Verification

- `@nexus/ui`: 535 de 535. Consola: suite completa en verde tras el cambio.
- Navegador, consola local (2026-12-07):
  - la paleta ⌘K enseña la X y cierra con ella;
  - «Eliminar» de un cliente abre su confirmación con X, y la X cancela sin borrar;
  - el diálogo «Conectar Instagram» trae su X.
