# Bug Fix: cerrar la ventana de Meta en Instagram o Messenger se ve como un fallo de Meta

- **Slug**: cerrar-meta-en-instagram-dice-error
- **Date**: 2026-12-07

## Changes

- `apps/console/src/lib/meta-fb-sdk.ts`: `loginForCode` rechaza con `noCodeReason(response.status)`.
- `apps/console/src/components/channels/meta-social-connect.tsx`:
  - el fallo recuerda si fue un cierre (`closed`);
  - en ese caso, título y cuerpo de «Se cerró la ventana de Meta», el logo del canal y sin la frase de ayuda del enlace del dueño.
- `apps/console/src/lib/__tests__/meta-fb-sdk.test.ts`: prueba nueva. `unknown`, `not_authorized` o sin estado dan «cancelled»; `connected` sin código da «no_code».

## Verification

- Antes del arreglo, la prueba nueva falla.
- Después: `meta-fb-sdk.test.ts`, 24 de 24; `meta-social-connect.test.tsx`, 13 de 13.
