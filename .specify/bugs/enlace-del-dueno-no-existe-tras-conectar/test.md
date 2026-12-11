# Bug Verification: «Este enlace no existe» justo después de conectar un canal

- **Slug**: enlace-del-dueno-no-existe-tras-conectar
- **Tested**: 2026-12-09
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

## Summary

La reproducción del diagnóstico, repetida con el arreglo, deja «¡Listo!» tras conectar y «Este
enlace ya se usó» al recargar, en WhatsApp, Instagram y Messenger. Las pruebas nuevas pasan y el
`/cso` sobre el diff no encuentra nada.

## Checks Performed

| Check | Command / Action | Result | Notes |
|-------|------------------|--------|-------|
| Reproducción (post-fix) | consola real (`next dev`) contra la API simulada, SDK de Meta sustituido en Playwright | pass | los tres canales; antes del arreglo, WhatsApp e Instagram decían «no existe» |
| Pruebas nuevas | `pnpm exec vitest run src/app/connect` | pass | 7 archivos, 61 pruebas, código 0, sin «Errors» |
| `/cso` (diff de `apps/console/src/app/connect/`) | skill `cso`, agente aparte de solo lectura | pass | sin hallazgos ≥ 8/10 |
| `verify.sh lint` y `verify.sh js` | `./scripts/verify.sh lint` y `./scripts/verify.sh js`, con los cuatro arreglos juntos | pass | lint «Todo verde», código 0. js, en la tercera ejecución sobre el árbol final: «Todo verde», código 0, sin línea «Errors»; `@nexus/ui` 549, consola 3208, panel 1144, companion-ui 190 y desktop 949 pruebas, y los dos `next build`. Las dos anteriores salieron con 1: la primera por un `.next/types` viejo del panel (la ruta `tickets/[id]`, hoy `tickets/[ref]`), la segunda porque cogió a medias el cambio del 409 y el 412 |

## Output Excerpts

```
[whatsapp after action (no reload)]  ¡Listo! Tu WhatsApp está conectado El número +34 600 000 000 ya está con tu agente.
[whatsapp after reload]              Este enlace ya se usó Pide uno nuevo a quien te lo envió.
[instagram after action (no reload)] ¡Listo! Tu Instagram está conectado @peluqueria_demo ya está con tu agente.
[messenger after action (no reload)] ¡Listo! Tu Messenger está conectado @peluqueria_demo ya está con tu agente.
  3 passed (22.3s)
```

Del `/cso`, verificado en la API:
- Un token gastado no sirve para nada más. `link_state` mira `consumed_at` antes que la caducidad,
  y todo POST pasa por `require_valid` con `FOR UPDATE` y da 410 `link_used`. Ningún camino vuelve
  a poner `consumed_at` a `None`.
- El GET de un enlace usado que no es de calendario solo dice `{state: "used"}`.
- La cookie es httpOnly, `sameSite: lax`, limitada a `/connect`, y `/connect/*` envía `no-referrer`.

El `/cso` añade una nota sin severidad: la cookie ya se quedaba con un token **válido** en los
caminos de error y en el paso de elegir cuenta. El arreglo solo alarga la vida de tokens que ya
están muertos.

## Residual Risks

- La API simulada imita el contrato de `GET`/`POST /console/channel-signup/{token}`, pero no es la
  API real. Que Next vuelva a pintar la página al tocar una cookie sí es real: es la consola de
  verdad. Con Meta real, solo en staging (como la 085).
- El texto al recargar es el que pide la spec («ya se usó · pide uno nuevo»). Que diga «¡Listo!» es
  un cambio de comportamiento pendiente de Luis (ver `fix.md`).

## Recommendation

Cerrar. Comprobar en staging con Meta real cuando se despliegue, junto a las pruebas pendientes de
la 085.
