# Bug Assessment: «Este enlace no existe» justo después de conectar un canal

- **Slug**: enlace-del-dueno-no-existe-tras-conectar
- **Created**: 2026-12-09
- **Source**: pasted text (encargo de la sesión de los tickets AU; lo vio el `/cso` de la 097 y Luis confirma que le ha pasado)
- **Verdict**: valid (reproducido en navegador)
- **Severity**: high

## Report

> Al terminar, la página borra su cookie `nx_owner_link_<canal>` (path `/connect`). Lo siguiente
> que se pinta, sea un refresco, un `router.refresh()` o la vuelta de Meta, ya no encuentra el
> token y enseña «Este enlace no existe» en vez de «ya está conectado».

Nota 15 de la implementación de la 097: la página del calendario no borra la cookie precisamente
por esto, y avisaba de que las de WhatsApp, Instagram y Messenger sí lo hacen.

## Symptom

El dueño del negocio abre el enlace, conecta su WhatsApp (o Instagram, o Messenger) en la ventana
de Meta y, en cuanto la conexión termina, la página dice «Este enlace no existe · Pide uno nuevo a
quien te lo envió». La conexión sí se hizo. Debería decir «¡Listo! Tu WhatsApp está conectado».
Al recargar sigue diciendo «no existe», cuando la spec 085 (5.6) pide «Este enlace ya se usó».

## Reproduction

Consola real (`next dev`) contra una API simulada mínima del enlace, con el SDK de Meta sustituido
en Playwright (`connect.facebook.net` y un iframe de `www.facebook.com` que publica el
`WA_EMBEDDED_SIGNUP`). Nada del repo cambia: el guion está en el scratchpad de la sesión
(`repro1/mock.mjs`, `repro.config.ts`, `repro.e2e.ts`).

1. `GET /connect/whatsapp/{token}` → 303 a `/connect/whatsapp` con la cookie `nx_owner_link`.
2. «Conectar mi WhatsApp» → la ventana simulada devuelve código y WABA → `ownerConnectAction`.
3. Sin recargar, la página pasa a otra cosa.

Resultado (2026-12-09):

```
[whatsapp open]  Conecta el WhatsApp de Peluquería Demo … Conectar mi WhatsApp | cookies=["nx_owner_link"]
[whatsapp after action (no reload)]  Este enlace no existe Pide uno nuevo a quien te lo envió. | cookies=[]
[whatsapp after reload]              Este enlace no existe Pide uno nuevo a quien te lo envió. | cookies=[]
[instagram open]  Conecta el Instagram de Peluquería Demo … Conectar mi Instagram | cookies=["nx_owner_link_instagram"]
[instagram after action (no reload)] Este enlace no existe Pide uno nuevo a quien te lo envió. | cookies=[]
[instagram after reload]             Este enlace no existe Pide uno nuevo a quien te lo envió. | cookies=[]
```

Messenger usa la misma acción que Instagram (`[kind]/actions.ts`); en la primera pasada el guion
no encontró su botón («Entrar con Facebook»), así que solo se comprobó por lectura.

## Suspected Code Paths

- `apps/console/src/app/connect/whatsapp/actions.ts` — `ownerConnectAction` hace
  `jar.delete({ name: OWNER_LINK_COOKIE, path: "/connect" })` al conectar.
- `apps/console/src/app/connect/[kind]/actions.ts` — `settle()` borra `ownerLinkCookie(kind)` cuando
  el estado es `connected` (Instagram y Messenger, también tras elegir cuenta).
- `apps/console/src/app/connect/whatsapp/page.tsx` y `[kind]/page.tsx` — sin cookie, `dead("unknown")`.
- `apps/console/src/app/connect/calendar/actions.ts` — la página de la 097 ya no la borra y explica
  por qué; es la comparación.
- `specs/040-enlace-whatsapp-del-cliente/spec.md` (requisito 6) — «Al conectar, la cookie se borra»:
  el origen del diseño.

## Root Cause Hypothesis

Confianza alta (reproducido). Una Server Action que cambia cookies hace que Next devuelva, junto
con su respuesta, la página actual pintada de nuevo en el servidor. Las dos acciones del enlace del
dueño borran la cookie del token justo al conectar. La página vuelve a pintarse en esa misma
respuesta, ya sin token, y `page.tsx` responde `dead("unknown")`. Ese árbol sustituye al
componente cliente, que estaba a punto de enseñar «¡Listo!». No hace falta ningún
`router.refresh()`: la página del dueño pasa `onDone` y no lo llama, y la ventana de Meta es un
popup sin vuelta. El borrado venía del requisito 6 de la 040, escrito antes de que la 085 y la 097
pasaran por aquí.

## Proposed Remediation

**Preferred**: el mismo camino que la página del calendario (un flujo por concepto). Las acciones
dejan de borrar la cookie al conectar; caduca sola en una hora (`OWNER_LINK_MAX_AGE`). Así:

- La acción no cambia cookies y Next no vuelve a pintar la página: queda «¡Listo!» con el número o
  la cuenta.
- Al recargar, el token sigue ahí, la API dice `state: "used"` y la página enseña «Este enlace ya se
  usó», que es lo que piden la 040 (3) y la 085 (5.6).

Sin cambios en la API ni en el esquema.

**Alternatives**:
- Que al recargar diga «¡Listo! ya está conectado», como el calendario. Exige que
  `GET /console/channel-signup/{token}` diga de un enlace usado su canal y si sigue conectado, y
  contradice la 085 («un enlace muerto no dice qué canal era», 5.6). Es un cambio de comportamiento
  y necesita enmendar 040 y 085, así que no entra en un fix. Queda como propuesta para Luis.
- Borrar la cookie en otro momento (desde una ruta, al cargar la página usada): más piezas para
  algo que la caducidad de una hora ya resuelve, con el token ya gastado.

**Files likely to change**:
- `apps/console/src/app/connect/whatsapp/actions.ts`
- `apps/console/src/app/connect/[kind]/actions.ts`
- `apps/console/src/app/connect/whatsapp/link-cookie.ts` (comentario)
- `apps/console/src/app/connect/calendar/actions.ts` (comentario: ya no es «a diferencia de»)
- `specs/040-enlace-whatsapp-del-cliente/spec.md` (requisito 6, enmienda fechada)
- `docs/canales.md`, si describe el borrado

**Tests to add or update**:
- `connect/whatsapp/__tests__/actions.test.ts` (nueva): conectar devuelve el número y no toca la cookie.
- `connect/[kind]/__tests__/actions.test.ts` (nueva): conectar y completar la elección no tocan la cookie.
- Comprobación en navegador con el mismo guion: «¡Listo!» sin recargar y «Este enlace ya se usó» al recargar.

## Risks & Considerations

- Seguridad: el token, ya gastado, se queda hasta una hora en una cookie httpOnly limitada a
  `/connect`. La API lo rechaza para todo salvo `GET`, que de un enlace usado solo dice `used`.
  Es lo que la 097 aceptó para el calendario. Pasa por `/cso` igualmente, porque invierte una
  decisión de la 040.
- En un dispositivo compartido, quien abra `/connect/whatsapp` en esa hora ve «Este enlace ya se
  usó»: no revela nada que la página no dijera antes.

## Open Questions

- (Para Luis, no bloquea) ¿Quiere que al recargar diga «ya está conectado» como el calendario? Es
  la alternativa 1: enmienda de 040 y 085 y un campo nuevo en la API.
