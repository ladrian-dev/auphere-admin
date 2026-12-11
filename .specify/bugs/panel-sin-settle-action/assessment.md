# Bug Assessment: el panel de operador no asienta las llamadas a sus acciones

- **Slug**: panel-sin-settle-action
- **Created**: 2026-12-09
- **Source**: pasted text (encargo de la sesión de los tickets AU; lo dejó abierto `consola-congelada-tras-cambios`)
- **Verdict**: valid
- **Severity**: medium

## Report

> Toda llamada desde el navegador a una acción `"use server"` va envuelta en `settleAction` en la
> consola, y la regla `console/settle-server-actions` lo exige. El panel (`apps/admin`) no tiene ni
> la utilidad ni la regla. Una llamada que no llega al servidor deja botones ocupados o pantallas
> colgadas.

## Symptom

En el panel, si la llamada a una Server Action no llega a su respuesta (sin red, una página de
error del borde, una pestaña de un despliegue anterior), la promesa se rechaza en el navegador.
Un `setBusy(true) … setBusy(false)` sin `finally` se queda ocupado para siempre, sin aviso. Una
transición que lanza cae en el error boundary. Lo esperado es lo de la consola: la rama `!res.ok`
de quien llama lo dice y libera el botón.

## Reproduction

1. Abrir en el panel cualquier pantalla con un botón que llame a una acción (p. ej. «Pausar» en el
   menú de acciones de un cliente).
2. Cortar la red del navegador (o bloquear el `POST` de la acción) y pulsar.
3. La promesa se rechaza. Con `setBusy` sin `finally`, el botón no vuelve; con `try/finally`, vuelve
   sin decir nada.

Es el mismo mecanismo que se reprodujo en la consola el 2026-12-08 (`consola-congelada-tras-cambios`,
ampliación). El panel usa el mismo Next 16.2.11.

## Suspected Code Paths

Inventario (barrido de importaciones, 2026-12-09):

- 31 módulos `"use server"` en `apps/admin/src`.
- 87 archivos de cliente los importan, con unas 145 llamadas. Más llamadas:
  `models/deployment-dialogs.tsx` (12), `tenants/[id]/billing/membership-card.tsx` (7),
  `_integrations/connector-actions.tsx` (6).
- Acciones que llegan como **valor** y que una regla no ve:
  - `tenants/[id]/agent/page.tsx` pasa `stageAction` y `updateAction`;
  - `tenants/[id]/backchannel/page.tsx` pasa `registerAction`, `updateAction` y `deregisterAction`;
  - `(auth)/login/login-form.tsx` usa `useActionState(loginAction)`;
  - `agent/evals/evals-section.tsx` usa `<form action={onCreateDataset}>` y `<form action={onCreateCase}>`.
    Son funciones locales que llaman a las acciones, así que las cubre la regla.
- `apps/admin/src/lib/action-result.ts`: el fallo del panel es `{ ok: false, error, code? }`, no el
  `{ ok: false, status, message, code }` de la consola.

## Root Cause Hypothesis

Confianza alta. `settleAction` y su regla nacieron en la consola (AU-5) y el arreglo dejó fuera el
panel a sabiendas («Fuera: el panel no tiene la regla»). Nada en el panel convierte en resultado
el rechazo de una acción en el navegador.

## Proposed Remediation

**Preferred**:

1. **La regla, compartida.** `settle-server-actions` pasa de `apps/console/eslint/` a
   `@nexus/ui/eslint`, que las dos apps ya cargan. Es JS sin dependencias, así que no toca el
   lockfile. Hoy calcula `src` a partir de la ubicación de su propio archivo; pasa a recibirlo como
   opción (`srcDir`), y cada app la activa en `error` con su `src`. No entra en `recommended`,
   porque el escritorio y `companion-ui` no tienen Server Actions. En la consola cambia de nombre:
   `console/settle-server-actions` pasa a `nexus-ui/settle-server-actions`.
2. **La utilidad, copiada con la misma forma.** `apps/admin/src/lib/settle-action.ts`, con la firma
   `settleAction(call, asFailure?)` de la consola. No se comparte por tres motivos:
   - Depende de `next/navigation` (`unstable_rethrow`, `unstable_isUnrecognizedActionError`) y
     `@nexus/ui` no depende de `next`. Añadirlo como par crearía otra resolución de `next` en el
     lockfile único (la memoria «lockfile único y pares compartidos»), y la comprobación de versión
     anterior podría mirar otra instancia de Next.
   - El fallo tiene otra forma en cada app: `{ status, message }` en la consola, `{ error }` en el
     panel.
   - El aviso de versión anterior también: la consola lo pasa a `TabGuard`; el panel no tiene
     `TabGuard`. Lo que queda en común es un `try/catch`.
3. **Qué ve el operador.** Sin respuesta: `{ ok: false, error: "No se pudo hablar con el servidor.
   Inténtalo de nuevo.", code: "unreachable" }`. Con una versión anterior: `code: "stale_build"`,
   la misma frase de recargar, y un único aviso de sonner con «Recargar», porque el panel no tiene
   `TabGuard`. `redirect()` y `notFound()` pasan. En el servidor, el error sigue tal cual.
4. **El codemod es la regla.** Se corre `eslint --fix` con solo esa regla sobre `apps/admin/src`.
   Después, a mano:
   - las acciones que llegan por props;
   - el login con `useActionState`;
   - los `tsc` que señalen acciones que no devuelven `{ ok }`.

**Alternatives**:
- `@nexus/ui` con un núcleo sin Next y las funciones inyectadas: comparte un `try/catch` y obliga a
  cada app a envolverlo. No compensa.
- Copiar también la regla en `apps/admin/eslint/`: dos copias de un AST que ya tiene un sitio común.

**Files likely to change**:
- `packages/ui/eslint/settle-server-actions.js` (movida desde la consola) y `packages/ui/eslint/index.js`
- `apps/console/eslint.config.mjs`, `apps/console/eslint/settle-server-actions.mjs` (se va),
  `apps/console/src/lib/__tests__/settle-server-actions-rule.test.ts` y tres comentarios
- `apps/admin/eslint.config.mjs`, `apps/admin/src/lib/settle-action.ts` (nuevo) y sus llamadas
- `docs/console.md` y `docs/admin.md`

**Tests to add or update**:
- La prueba de la regla en la consola, contra la regla compartida con `srcDir`.
- `apps/admin/src/lib/__tests__/settle-action.test.ts`: pasa lo que contestó la acción; sin
  respuesta es `unreachable` con la frase; una versión anterior es `stale_build` y avisa una vez;
  `redirect()` pasa.
- Una prueba de la regla en el panel contra un módulo `"use server"` real del panel.

## Risks & Considerations

- Envolver puede callar un fallo que antes se veía: un resultado descartado, o una transición que
  caía al error boundary. Hay que revisar a mano los sitios que no leen `res.ok`.
- Las acciones que no devuelven `{ ok }` (devuelven `void` o lanzan) no encajan en la firma: o
  `asFailure`, o cambiar su contrato.
- `docs/admin.md` tiene que contar la regla.

## Open Questions

Ninguna que bloquee.
