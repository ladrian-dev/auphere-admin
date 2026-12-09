# Bug Assessment: la consola enseña el mensaje de error del servidor tal cual

- **Slug**: mensaje-del-servidor-en-pantalla
- **Created**: 2026-12-09
- **Source**: pasted text (encargo de la sesión de los tickets AU; lo dejó abierto `consola-congelada-tras-cambios`)
- **Verdict**: valid
- **Severity**: medium

## Report

> Unas 43 pantallas de la consola pintan `res.message` de un fallo del servidor sin traducir, y eso
> va contra el principio III. Barrido de verdad sin fiarse del 43: `res.message`, `result.message`,
> `error.message` y similares que lleguen a la UI. Sustituir cada uno por un texto traducido por
> código de error, con el i18n que ya existe. Si tiene sentido, una regla de lint o una prueba que
> impida volver a hacerlo.

## Symptom

Cuando una acción falla, la pantalla enseña el `detail` de la API, que es una frase de
desarrollador en inglés o un código suelto. Ejemplos reales de `api/console/`: «Unknown agent»,
«file exceeds 10 MB», «Thread is archived», «Meta did not answer», «unknown member»,
`mode_not_supported`. En una consola en español, el partner lee «Unknown agent» en un aviso.
Lo esperado: una frase en su idioma, por código si la consola tiene una, y si no por el tipo de
fallo.

Nota sobre el principio: el III de la constitución habla de lo que lee el agente. El comentario de
`ActionResult` (`lib/actions.ts`) ya lo cita para esto («`message` is for logs, never for a person
(principle III)»), así que se mantiene la referencia. Con la constitución en la mano, lo que se
incumple es más bien el V, «la pantalla no miente»: un estado de error con texto de desarrollador.

## Reproduction

1. En la consola, provocar un fallo de una acción cuyo endpoint responde con un `detail` de texto.
   Por ejemplo, subir a Conocimiento un archivo que la API rechaza, o actuar sobre una conversación
   archivada.
2. El aviso dice el `detail` en inglés («Thread is archived»).

Por lectura: `toast.error(res.message)` en `components/playground/playground.tsx:122`, y lo mismo en
otros 40 sitios (abajo). `actionErrorText` (`lib/action-error.ts:43`) devuelve `res.message` en
cualquier 4xx sin código conocido.

## Suspected Code Paths

Barrido del 2026-12-09 en `apps/console/src`, sin pruebas: 100 apariciones de `.message` en 58
archivos. Llegan a la pantalla como fallo de una acción:

- **`res.message` directo a un aviso o un estado de error**, en 41 sitios y 18 archivos:
  `playground.tsx` (5), `knowledge-table.tsx` (6), `channel-card.tsx` (4), `notifications-list.tsx`
  (4), `keys-list.tsx` (3), `machine-clients.tsx` (2), `machines-list.tsx` (2),
  `workstation-panel.tsx` (2), `team-lists.tsx` (2), `clients/new/wizard.tsx` (3, uno a un campo),
  `summary/settings-form.tsx`, `builder/channel-catalog.tsx`, `channels/templates-section.tsx`,
  `channels/meta-social-card.tsx`, `channels/template-composer.tsx`,
  `shell/console-command-palette.tsx`, `agent-tools/agent-settings-form.tsx` y
  `team/invite-dialog.tsx`.
- **`result.message ?? …`** en `(auth)/invite/[token]/accept-form.tsx:61`.
- **`err.message`** de una excepción, a un aviso: `clients/new/wizard.tsx:282`.
- **`actionErrorText`** (`lib/action-error.ts`), el traductor que ya existe (23 archivos lo usan),
  deja pasar `res.message` con un 4xx sin código conocido.
- **Casos que no son este fallo**, revisados y fuera:
  - `error-boundary.tsx`: el detalle técnico solo lo ve un miembro del partner, y solo sin digest.
    Es una decisión documentada.
  - `calendar-connect.tsx`: `view.message` ya sale traducido.
  - `catalog_error.message` de Meta: va dentro de una frase traducida («Meta dice: …»), por diseño.
  - `schedule-actions.tsx`: solo con `status 0`, cuyo mensaje es de la propia consola.
  - Hallazgos, propuestas y problemas del constructor (`finding.message`, `pr.message`,
    `problem.message`): son contenido que la API da en una respuesta correcta, no el fallo de una
    acción.
  - `toast.message(…)`: es una función de sonner.

## Root Cause Hypothesis

Confianza alta. `ActionResult` lleva `message` (el `detail` de la API, para los logs) junto al
`code`, y es un `string`: nada impide pintarlo. Las pantallas lo usaron como frase. El traductor que
existe (`actionErrorText`) no se usa en todas partes y, además, deja pasar el texto en los 4xx.
`settleAction` ya tuvo que poner una frase traducida en `message` porque «unas 40 pantallas lo
enseñan tal cual».

## Proposed Remediation

**Preferred**:

1. **Un solo traductor.** `actionErrorText(res, t)` traduce siempre y nunca devuelve `res.message`:
   - primero el código con frase propia (`WORDED`, como hoy);
   - después, el estado:
     - 401/403: «Tu rol no permite esta acción»;
     - 400/422: datos no válidos;
     - 404/410: ya no existe;
     - 409/412: cambió mientras tanto;
     - 413: demasiado grande;
     - 429: demasiados intentos;
     - 0 y 5xx (y cualquier otro): «No se pudo hablar con el servidor».

   Son claves nuevas `common.error.*` en español e inglés. No empiezan por `common.error.backend`,
   el único prefijo común que copia la app móvil, así que el móvil no cambia.
2. **Los 45 sitios** pasan por `actionErrorText(res, t)`, conservando las frases por código que ya
   tienen delante (`undo_window_closed`, 413, 409 duplicado…).
3. **Que no vuelva.** Con `no-restricted-syntax` en `apps/console/eslint.config.mjs`, sin código de
   regla nuevo, un `.message` de un fallo no puede llegar a:
   - un aviso (`toast.*(x.message)`);
   - un estado de error (`setError(x.message)` y parecidos);
   - un JSX (`{x.message}`).

   Lo que sí sea contenido lleva un `eslint-disable` con su motivo. Más una prueba de
   `actionErrorText`: un código desconocido con un mensaje crudo nunca vuelve crudo.

**Alternatives**:
- Quitar `message` de `ActionResult` (o renombrarlo a `detail`): obliga a tocar todo lo que lo lee
  para los logs y `settleAction`, y un `detail` se podría pintar igual. El lint ataca el uso, que
  es el problema.
- Mapear el vocabulario completo de códigos de cada endpoint: la API usa `detail` de texto en 142
  sitios de `api/console`. Es una spec, no un fix. El reparto por estado cubre lo que hoy sale
  crudo, y los códigos con frase propia siguen ganando.

**Files likely to change**:
- `apps/console/src/lib/action-error.ts` y su prueba
- `apps/console/src/i18n/lanes/*.ts` (claves `common.error.*`) o `i18n/messages.ts`
- Los 18–20 archivos de componentes de la lista
- `apps/console/eslint.config.mjs`
- `docs/console.md` («Reglas que no se negocian»)

**Tests to add or update**:
- `lib/__tests__/action-error.test.ts`: cada estado da su frase; un 4xx con `message` crudo y sin
  código conocido no lo devuelve; un código con frase propia gana.
- Las pruebas de componentes que esperaban el texto crudo se ajustan a la frase.

## Risks & Considerations

- Un 4xx cuyo `detail` era una frase útil pierde detalle. Se acepta, porque el texto era inglés de
  desarrollador. Si algún endpoint lo necesita, se le da un código con frase propia.
- Las pruebas de componentes que comprobaban el texto crudo cambian.
- La app móvil no comparte las claves nuevas. Si se toca el texto de `common.error.backend`, hay que
  regenerar. No está previsto.

## Open Questions

Ninguna que bloquee.
