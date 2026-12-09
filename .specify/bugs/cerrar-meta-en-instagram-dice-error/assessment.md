# Bug Assessment: cerrar la ventana de Meta en Instagram o Messenger se ve como un fallo de Meta

- **Slug**: cerrar-meta-en-instagram-dice-error
- **Created**: 2026-12-07
- **Source**: captura del ticket AU-6 del panel (2026-12-04 13:15 UTC): «No se pudo conectar · Meta no devolvió el código de autorización», al conectar Instagram desde Canales del agente.
- **Verdict**: valid
- **Severity**: low

## Symptom

Al conectar Instagram o Messenger, cerrar la ventana de Meta sin terminar da «No se pudo conectar · Meta no devolvió el código de autorización», con el icono de error. Lo esperado es lo mismo que en WhatsApp desde el 2026-11-26 (049, 7.2): «Se cerró la ventana de Meta · No se conectó nada», con el logo del canal.

## Reproduction

1. Canales del agente → Instagram → Conectar.
2. Cerrar la ventana de Meta.
3. Sale el fallo con «Meta no devolvió el código».

## Suspected Code Paths

- `apps/console/src/lib/meta-fb-sdk.ts`, `loginForCode`:
  - solo trata `not_authorized` como «cancelled»;
  - una ventana cerrada llega con `status: "unknown"` y acaba en «no_code».
  - `loginWithMeta` (WhatsApp) ya usa `noCodeReason`.
- `apps/console/src/components/channels/meta-social-connect.tsx`: el diálogo de fallo dice siempre «No se pudo conectar», también con «cancelled».

## Root Cause Hypothesis

Confianza alta. El arreglo del 2026-11-26 (`noCodeReason`) se aplicó solo al alta de WhatsApp. Instagram y Messenger llaman a `loginForCode`, que conservaba la regla anterior.

## Proposed Remediation

- Usar `noCodeReason` también en `loginForCode`.
- En el diálogo de Instagram y Messenger, decir el cierre igual que el velo de WhatsApp: `channels.proto.veil.closed` y su cuerpo, con el logo del canal.
