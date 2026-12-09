# Bug Verification: el panel de operador no asienta las llamadas a sus acciones

- **Slug**: panel-sin-settle-action
- **Tested**: 2026-12-09
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

## Summary

La regla compartida está en `error` en la consola y en el panel, y los dos pasan el lint sin
avisos. El `/cso` sobre la entrada y la salida del panel no encuentra nada. Las 145 llamadas del panel van envueltas, también las que llegan por props y la del login.
Tipos y pruebas del panel en verde. Ninguna llamada descarta su resultado.

## Checks Performed

| Check | Command / Action | Result | Notes |
|-------|------------------|--------|-------|
| Inventario (rojo) | `pnpm exec eslint src -f json` en `apps/admin` con la regla encendida | 145 errores, 84 archivos | todos de `nexus-ui/settle-server-actions` |
| Codemod | `pnpm exec eslint src --fix` | 0 errores | ninguna otra regla tenía avisos, así que `--fix` solo tocó esta |
| Tipos del panel | `pnpm exec tsc --noEmit -p .` | pass | 20 errores tras el codemod (acciones sin `ok`, `findings`), resueltos; queda uno en `.next/types` viejo, ajeno (una ruta `tickets/[id]` renombrada) |
| Resultados descartados | `git grep` de `settleAction(` sin asignar ni devolver | 1 → 0 | «Reactivar» de `agent-toggle.tsx` |
| `catch` que quedaron muertos | revisión de los 10 archivos del codemod con `catch` | 1 con frase propia | `move-dialog.tsx`; el resto es del portapapeles o lo cubre `!res.ok` |
| Suite del panel | `pnpm exec vitest run` en `apps/admin` | pass tras ajustar 2 | 127 archivos y 1144 pruebas, código 0, sin línea «Errors»; fallaban `move-dialog` (frase) y `wizard-form` (mock de `next/navigation`) |
| Pruebas nuevas | `vitest run src/__tests__/settle-server-actions-lint.test.ts src/lib/__tests__/settle-action.test.ts` | pass | la de la configuración, vista en rojo con el `eslint.config.mjs` de `HEAD` |
| Lint del panel y de la consola | `pnpm exec eslint . --max-warnings 0` en cada app | pass | código 0 las dos |
| `/cso` (diff de la autenticación) | skill `cso`, modo diff, solo lectura: `(auth)/login/actions.ts`, `login-form.tsx`, `sin-acceso/sign-out-button.tsx`, `shell/user-menu.tsx` y `lib/settle-action.ts` | pass | sin hallazgos ≥ 8/10; ver «Del `/cso`» |
| Regla en la consola | `vitest run src/lib/__tests__/settle-server-actions-rule.test.ts` | pass | 9 pruebas, contra la regla de `@nexus/ui/eslint` |
| `verify.sh lint` y `verify.sh js` | `./scripts/verify.sh lint` y `./scripts/verify.sh js`, con los cuatro arreglos juntos | pass | lint «Todo verde», código 0. js, en la tercera ejecución sobre el árbol final: «Todo verde», código 0, sin línea «Errors»; `@nexus/ui` 549, consola 3208, panel 1144, companion-ui 190 y desktop 949 pruebas, y los dos `next build`. Las dos anteriores salieron con 1: la primera por un `.next/types` viejo del panel (la ruta `tickets/[id]`, hoy `tickets/[ref]`), la segunda porque cogió a medias el cambio del 409 y el 412 |

## Del `/cso`

- **Entrar.** Un intento sin respuesta vuelve como `{ error: "No se pudo hablar con el servidor…" }`.
  Nunca es `{ error: null }`, que es lo único que hace navegar a `redirectTo`. Aunque navegara, el
  layout del panel sigue pidiendo la cookie. El mensaje único para credenciales malas, cuenta
  inexistente o bloqueada no cambia.
- **Salir.** `closeSession` borra la cookie, quita la de suplantación y llama a `endSession`, que
  no lanza nunca. `logoutAction` solo puede «no responder» si la petición no llega o su respuesta
  se pierde. Entonces el navegador no recibe el borrado de la cookie, el panel lo dice con un aviso
  y no navega a `/login`. Antes la excepción quedaba sin capturar y tampoco navegaba. Reintentar
  cierra la sesión.
- **`settleAction`.** `unstable_rethrow` deja pasar `redirect()` y `notFound()`, así que la
  redirección a `/login` de una sesión caducada sigue funcionando. En el servidor vuelve a lanzar
  lo que recibió. Lo que lanzó el navegador queda en `info.cause` y no se enseña. Los avisos son
  texto, sin HTML.

## Output Excerpts

```text
$ pnpm exec eslint src -f json   # antes del codemod
[('nexus-ui/settle-server-actions', 145)]   84 archivos

$ pnpm exec vitest run src/__tests__/settle-server-actions-lint.test.ts   # eslint.config.mjs de HEAD
     × is an error for the panel's code
      Tests  1 failed | 1 passed (2)
```

## Not verified

- En el navegador no se forzó un fallo de red con el panel delante. El camino de
  `settleAction` está cubierto por sus pruebas, y las pantallas que leen `res.ok` ya pintaban
  `res.error`.
