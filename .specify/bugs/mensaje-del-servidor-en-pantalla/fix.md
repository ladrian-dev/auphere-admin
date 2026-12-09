# Bug Fix: la consola enseña el mensaje de error del servidor tal cual

- **Slug**: mensaje-del-servidor-en-pantalla
- **Fixed**: 2026-12-09
- **Assessment**: ./assessment.md
- **Status**: applied

## Summary

- **Un solo traductor que nunca devuelve el `detail`.** `actionErrorText(res, t)` da primero la
  frase del código, si la consola tiene una. Si no, la da el estado:

  | Estado | Clave | Frase |
  |--------|-------|-------|
  | 400, 422 | `common.error.invalid` | «El servidor no aceptó esos datos…» |
  | 404, 410 | `common.error.gone` | «Eso ya no existe…» |
  | 409 | `common.error.conflict` | «No se puede hacer en el estado en que está ahora…» |
  | 412 | `common.error.stale` | «Alguien lo cambió mientras tanto…» |
  | 413 | `common.error.tooLarge` | «Es demasiado grande…» |
  | 429 | `common.error.slowDown` | «Demasiados intentos seguidos…» |
  | 401, 403 | `common.forbidden` | «Tu rol no permite esta acción» |
  | 0, 5xx y cualquier otro | `common.error.backend` | «No se pudo hablar con el servidor» |

  Antes, un 4xx sin código conocido devolvía `res.message` tal cual.
- **Los sitios del barrido pasan por él.** Son 46 líneas en 21 archivos, más el `catch` del alta (`wizard.tsx`, `err.message` a `fail(…)`), que la regla no ve por su forma. Las frases por código
  que ya tenían delante se conservan: `undo_window_closed`, `escalation_shape`, el duplicado del
  alta y las de audiencia.
- **Que no vuelva.** Una regla `no-restricted-syntax` en `apps/console/eslint.config.mjs`, como
  `error`, rechaza:
  - leer `.message` de `res`, `result`, `gone`, `failure` o `answer`;
  - pasar un `.message` a un `toast.*(…)`, a la `description` de un aviso o a un `setX(…)`.

  Al encenderla dio 78 avisos en 46 líneas de 21 archivos. Era el inventario, y quedó a cero.

## Changes

| File | Change | Notes |
|------|--------|-------|
| `apps/console/src/lib/action-error.ts` | modified | `BY_STATUS`; nunca `res.message`; el tipo de entrada acepta `message` sin leerlo |
| `apps/console/src/lib/__tests__/action-error.test.ts` | modified | la prueba «a human 4xx passes through» fijaba la fuga: ahora cada estado da su frase |
| `apps/console/src/i18n/messages.ts` | modified | 6 claves `common.error.*`, en español e inglés |
| `apps/console/eslint.config.mjs` | modified | la regla, fuera de las pruebas |
| `apps/console/src/components/agent-draft/draft-edits.tsx` | modified | `SectionError` lleva `ok` y `status`: es el fallo que el guardado reparte a cada sección |
| `apps/console/src/components/agent-tools/agent-settings-form.tsx` | modified | la audiencia sin código propio cae en `actionErrorText` |
| `apps/console/src/components/channels/meta-refusal.ts` | added | `metaRefusal`: la excepción del rechazo de Meta (abajo), con su prueba en `__tests__/meta-refusal.test.ts` |
| `apps/console/src/components/channels/template-composer.tsx` | modified | crear una plantilla: `metaRefusal(res) ?? actionErrorText(res, t)` |
| `apps/console/src/components/channels/catalog-picker.tsx` | modified | la excepción del catálogo, anotada (abajo) |
| `apps/console/src/components/channels/templates-section.tsx` | modified | borrar una plantilla: `metaRefusal(res) ?? actionErrorText(res, t)`; `gone.message` pasa a `gone.text` (ya era una frase traducida) |
| `apps/console/src/components/schedules/schedule-actions.tsx` | modified | con estado 0 dice `common.error.backend` en vez de leerlo de `message` |
| `apps/console/src/app/(auth)/invite/[token]/accept-form.tsx` | modified | un fallo sin motivo conocido dice `common.error.backend` |
| `apps/console/src/app/(console)/clients/new/wizard.tsx` | modified | 3 sitios; el `catch` ya no enseña `err.message` |
| `apps/console/src/components/team/team-lists.tsx`, `invite-dialog.tsx` | modified | `act()` recibe el fallo con su estado |
| `apps/console/src/components/notifications/notifications-list.tsx` | modified | y `t` en las dependencias del `useCallback` |
| `knowledge-table.tsx`, `channel-catalog.tsx`, `channel-card.tsx`, `meta-social-card.tsx`, `summary/settings-form.tsx`, `keys-list.tsx`, `playground.tsx`, `console-command-palette.tsx`, `machine-clients.tsx`, `machines-list.tsx`, `workstation-panel.tsx` | modified | `toast.error(res.message)` y `setError(res.message)` pasan a `actionErrorText(res, t)` |
| `docs/console.md` | modified | la regla nueva en «Reglas que no se negocian»; el párrafo de `settleAction` ya no dice que 40 pantallas enseñan `message` |

## Decisiones tomadas sin Luis

- **Por estado, no por código de cada endpoint.** La API escribe `detail` de texto en 142 sitios.
  Mapear cada uno es una spec. El reparto por estado cubre todo lo que salía crudo. Los códigos
  con frase propia siguen ganando, y un endpoint que necesite más detalle se gana su código.
- **Dos excepciones, anotadas en el código con `eslint-disable` y su motivo.** Las dos citan a Meta
  dentro de una frase traducida, porque el motivo es lo que le dice al partner qué cambiar:
  - **El catálogo** (`catalog_meta_rejected`): «Meta no aceptó el cambio: {message}». Ya era así
    por diseño.
  - **La plantilla que Meta no deja crear o borrar** (`meta-refusal.ts`). La API la redacta en
    español para el partner («Meta rechazó la creación…: <motivo>», `meta_error_to_http`, un 422 o
    502 sin código). La pantalla solo la enseña si empieza por «Meta rechazó» y no trae código. Lo
    correcto sería un código `meta_rejected` con el motivo en `info`; eso es cambiar la API y queda
    abierto. Los otros llamadores de `meta_error_to_http` no llegan a una pantalla con su texto: el
    listado de plantillas ya decía `common.error.backend` y el del panel es otra app.
- **El 409 no dice por qué.** Casi ningún 409 de la consola es una edición a la vez que otra:
  «Thread is archived», «key is already revoked», «machine is archived», «already a member…». Por
  eso dice «no se puede en el estado en que está ahora» y deja «alguien lo cambió mientras tanto»
  para el 412, que sí es eso.
- **La regla mira los nombres que usan las pantallas**, no el tipo. Un `const saved = await …` con
  `saved.message` se le escaparía. Una regla con tipos pediría `typescript-eslint` con
  `parserOptions.project`, mucho más lenta, para un patrón que hoy no existe. A cambio, los
  selectores de aviso y de `setX(…)` cubren cualquier nombre.
- **El `message` sigue en `ActionResult`.** Es lo que va a los registros, y `settleAction` lo usa.
  Quitarlo o renombrarlo obliga a tocar todo lo que lo lee para registrar, y el lint ataca el uso.

## Revisado y fuera

- Quitar el catálogo (`channel-card.tsx`, `channel-catalog.tsx`): la API no llama a Meta
  (`clear_channel_catalog`); solo puede fallar con un 404, y eso lo dice `actionErrorText`.

- `builder/reception-section.tsx` (`p.message` de `info.problems`): son los problemas del validador
  del spec (`agent_spec/validator.py`), escritos en español para el partner. Es contenido.
- `billing/card-section.tsx` (`info.message` de Stripe): va dentro de «card.error.provider», igual
  que el catálogo.
- `faqs-section.tsx` (`more.message`), `playground/transcript.ts` (`action.message`): ya son frases
  traducidas.
- `wizard-state.ts:311` (`lookup.message`): `decideWizardRefCheck` solo la usan sus pruebas; el
  alta comprueba la referencia en `wizard.tsx`, que ya pasa por `actionErrorText`.
- `error-boundary.tsx`, `calendar-connect.tsx`, `finding.message`, `copilot`, `env.ts`,
  `_guard.ts`: lo que dice la evaluación.

## Lo que queda abierto

- Un código `meta_rejected` en la API para la plantilla nueva, con el motivo en `info`, para quitar
  la excepción por prefijo.
- `decideWizardRefCheck` es código sin uso. No se borra aquí.
- La app móvil no cambia. Las claves nuevas no empiezan por `common.error.backend`, el único prefijo
  común que copia `gen-i18n.mts`. Se regeneró y el resultado no cambió.
