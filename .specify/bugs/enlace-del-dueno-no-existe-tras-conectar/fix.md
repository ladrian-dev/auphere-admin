# Bug Fix: «Este enlace no existe» justo después de conectar un canal

- **Slug**: enlace-del-dueno-no-existe-tras-conectar
- **Fixed**: 2026-12-09
- **Assessment**: ./assessment.md
- **Status**: applied

## Summary

Las acciones del enlace del dueño (WhatsApp, Instagram y Messenger) ya no borran la cookie del
token al conectar. Como la acción no toca cookies, Next no vuelve a pintar la página y se queda
«¡Listo!». Al recargar, la página dice «Este enlace ya se usó». Es el camino de la página del
calendario (097), sin cambios en la API.

## Changes

| File | Change | Notes |
|------|--------|-------|
| `apps/console/src/app/connect/whatsapp/actions.ts` | modified | `ownerConnectAction` ya no borra `nx_owner_link` |
| `apps/console/src/app/connect/[kind]/actions.ts` | modified | `settle()` ya no borra la cookie del canal; deja de ser `async` y de recibir el canal |
| `apps/console/src/app/connect/whatsapp/link-cookie.ts` | modified | el porqué, junto a `OWNER_LINK_COOKIE`, que es donde lo buscará quien vuelva |
| `apps/console/src/app/connect/calendar/actions.ts` | modified | comentario: ya no es «a diferencia de los enlaces del dueño», sino «como» |
| `specs/040-enlace-whatsapp-del-cliente/spec.md` | modified | requisito 6, enmienda fechada: la cookie se queda y caduca sola |
| `apps/console/src/app/connect/whatsapp/__tests__/actions.test.ts` | added test | conectar no toca la cookie |
| `apps/console/src/app/connect/[kind]/__tests__/actions.test.ts` | added test | conectar y completar la elección no tocan la cookie |

`docs/canales.md` no describía el borrado: no cambia. `specs/085-…/tasks.md` lo cuenta como hecho
el 2026-11-27; es un registro histórico y se deja igual.

## Tests Added or Updated

- `connect/whatsapp/__tests__/actions.test.ts::connects with the cookie's token and leaves the cookie alone`
- `connect/[kind]/__tests__/actions.test.ts::connects with the channel's cookie and leaves the cookie alone`
- `connect/[kind]/__tests__/actions.test.ts::leaves the cookie alone after picking the account too`

Las tres se vieron en rojo antes del arreglo («expected "vi.fn()" to not be called at all, but
actually been called 1 times»). Fijan el mecanismo, no el texto: que la página se vuelva a pintar
al tocar una cookie es cosa de Next y solo se ve en un navegador. Por eso el comentario de
`OWNER_LINK_COOKIE` explica el porqué.

## Local Verification

- `pnpm exec vitest run src/app/connect` → 7 archivos, 61 pruebas, código 0, sin «Errors».
- Navegador, con el guion de la reproducción (consola real contra la API simulada y el SDK de Meta
  sustituido):

```
[whatsapp after action (no reload)]  ¡Listo! Tu WhatsApp está conectado El número +34 600 000 000 ya está con tu agente. … | cookies=["nx_owner_link"]
[whatsapp after reload]              Este enlace ya se usó Pide uno nuevo a quien te lo envió.
[instagram after action (no reload)] ¡Listo! Tu Instagram está conectado @peluqueria_demo ya está con tu agente. …
[instagram after reload]             Este enlace ya se usó …
[messenger after action (no reload)] ¡Listo! Tu Messenger está conectado @peluqueria_demo ya está con tu agente. …
[messenger after reload]             Este enlace ya se usó …
```

## Deviations from Assessment

Ninguna.

## Follow-ups

- Para Luis: al recargar dice «Este enlace ya se usó · Pide uno nuevo a quien te lo envió», como
  piden la 040 y la 085. Para el dueño que acaba de conectar, «pide uno nuevo» se lee raro. Que
  diga «¡Listo!» como el calendario es un cambio de comportamiento: enmienda de 040 y 085 y un
  campo en `GET /console/channel-signup/{token}`.
