# Bug Fix: el panel de operador no asienta las llamadas a sus acciones

- **Slug**: panel-sin-settle-action
- **Fixed**: 2026-12-09
- **Assessment**: ./assessment.md
- **Status**: applied

## Summary

- **La regla, compartida.** `settle-server-actions` vive ahora en `@nexus/ui/eslint` y se llama
  `nexus-ui/settle-server-actions`. Cada app la enciende como `error` con su `srcDir`.
- **El panel tiene su `settleAction`.** Es una copia de la de la consola con el fallo del panel:
  `{ ok: false, error, code }`, más un aviso único con «Recargar» cuando la pestaña es de un
  despliegue anterior.
- **El codemod.** La regla envolvió las 145 llamadas de 84 archivos. A mano se envolvieron las
  6 llamadas a acciones que llegan por props y el login (`useActionState`).
- **Lo que no encajaba.** Se ajustaron las 5 acciones cuya respuesta no lleva `ok` y las 3
  pantallas que el envoltorio había dejado mudas o con otra frase.

## Changes

| File | Change | Notes |
|------|--------|-------|
| `packages/ui/eslint/settle-server-actions.js` | added (movida) | desde `apps/console/eslint/settle-server-actions.mjs`; recibe `srcDir` como opción obligatoria |
| `packages/ui/eslint/index.js` | modified | la registra en el plugin, fuera de `recommended` |
| `apps/console/eslint/settle-server-actions.mjs` | removed | |
| `apps/console/eslint.config.mjs` | modified | `nexus-ui/settle-server-actions` con `srcDir` |
| `apps/console/src/lib/__tests__/settle-server-actions-rule.test.ts` | modified | contra la regla compartida, con `srcDir` |
| `apps/console/src/lib/settle-action.ts`, `apps/console/src/components/reservas/settings/actions-context.tsx` | modified | comentarios con el nombre nuevo |
| `apps/admin/eslint.config.mjs` | modified | la regla como `error` en `src/**`, salvo pruebas |
| `apps/admin/src/lib/settle-action.ts` | added | `settleAction(call)` y `settleAction(call, asFailure)` |
| 84 archivos de `apps/admin/src` | modified (codemod) | `eslint --fix` |
| `agent/editor.tsx`, `agent/runtime-capabilities.tsx`, `backchannel/owners-table.tsx`, `backchannel/register-form.tsx` | modified | las acciones que llegan por props, envueltas a mano |
| `(auth)/login/login-form.tsx` | modified | `useActionState(signIn)`: sin respuesta, `{ error }` con la frase |
| `(auth)/login/actions.ts` | modified | `logoutAction` devuelve `{ ok: true }` |
| `(auth)/sin-acceso/sign-out-button.tsx`, `components/shell/user-menu.tsx` | modified | cerrar sesión sin respuesta lo dice y no lleva a `/login` (la cookie sigue) |
| `tenants/new/wizard-form.tsx` | modified | slug: sin respuesta no marca nada; alta: `{ kind: "error" }`; solo envío: `{ notSaved }` sin el `try/catch` que ya no hacía falta |
| `components/shell/command-palette.tsx` | modified | el índice: sin respuesta, el mismo aviso que antes daba el `.catch` |
| `builder/sector-guides/generated-guide.tsx`, `promote-dialog.tsx` | modified | `"findings" in result`: el fallo sin respuesta no trae hallazgos |
| `tenants/[id]/billing/move-dialog.tsx` | modified | sin respuesta conserva sus frases («Puede que no haya cambiado nada…»), que el `catch` ya no alcanzaba |
| `tenants/[id]/conversations/agent-toggle.tsx` | modified | «Reactivar» desde el aviso descartaba el resultado; ahora dice si falla |
| `apps/admin/src/lib/__tests__/settle-action.test.ts` | added test | lo que contestó la acción pasa; sin respuesta es `unreachable` con la frase; versión anterior, `stale_build` y un aviso; `redirect()` pasa; otro vocabulario |
| `apps/admin/src/__tests__/settle-server-actions-lint.test.ts` | added test | la regla está en `error` para el código y apagada en las pruebas |
| `tenants/new/__tests__/wizard-form.test.tsx` | modified | el mock de `next/navigation` conserva el resto del módulo, que `settleAction` necesita |
| `docs/admin.md` | modified | sección «Server Actions desde el navegador» |
| `docs/console.md` | modified | la regla, con su nombre y su sitio nuevos |

## Decisiones tomadas sin Luis

- **La segunda sobrecarga del panel admite respuestas sin `ok`.** En esto se separa de la consola.
  Cinco acciones del panel son anteriores a la convención:
  - el login, `{ error }`;
  - el slug, `{ available }`;
  - el alta, `{ kind }`;
  - lo que sigue a un cliente de solo envío, `{ notSaved }`;
  - el índice de la paleta.

  Cambiar su contrato arrastraba pruebas y pantallas que no son este arreglo. Con `asFailure`,
  cada llamada dice qué significa para ella quedarse sin respuesta.
- **El slug sin respuesta no se marca ni libre ni ocupado.** Si de verdad está ocupado, crear el
  cliente lo dice.
- **La prueba de la regla en el panel mira la configuración**, no un módulo `"use server"` real.
  La lógica de la regla ya se prueba en la consola con `RuleTester`. `verify.sh lint` pasa la
  regla por todo `apps/admin/src`, así que una llamada sin envolver pone el lint en rojo.

## Tests

- `settle-action.test.ts`: 5 pruebas, en verde. La del otro vocabulario se reescribió con una
  respuesta sin `ok`, el caso del login.
- `settle-server-actions-lint.test.ts`: en rojo con el `eslint.config.mjs` de `HEAD` (la regla no
  estaba) y en verde con el arreglo.
- Antes del codemod, el lint del panel con la regla encendida daba 145 errores en 84 archivos.
  Después da 0.
