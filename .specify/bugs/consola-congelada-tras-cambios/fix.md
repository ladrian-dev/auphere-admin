# Bug Fix: la consola se queda congelada y en blanco

- **Slug**: consola-congelada-tras-cambios
- **Date**: 2026-12-07

## Changes

**Una pestaña, una cuenta**
- `apps/console/src/components/shell/tab-guard.tsx` (nuevo). `TabGuard` escribe en `localStorage` (`nexus-console.account`) para quién se pintó la página, y recarga si otra pestaña lo cambia o si la pestaña vuelve al frente con otro valor. Con el almacenamiento bloqueado no hace nada.
- `apps/console/src/lib/tab-account.ts` (nuevo). Hash SHA-256 de tipo, usuario y membresía: `localStorage` no guarda ningún id.
- `apps/console/src/app/layout.tsx`: monta `TabGuard`, salvo si la API no pudo decir quién entra.

**Versión anterior**
- `reportIfStaleBuild` y el oyente de `unhandledrejection` reconocen `UnrecognizedActionError`. Muestran un aviso único con «Recargar» (`shell.staleBuild`, en español e inglés).
- `apps/console/src/components/inbox/inbox-view.tsx`: la reconexión de la bandeja ya no traga ese error.

**«Reintentar»**
- `apps/console/src/components/error-boundary.tsx`: `router.refresh()` y luego `reset()`, en una transición. Con un error de versión anterior, recarga.

**Acciones**
- `apps/console/src/lib/actions.ts`: `run()` deja pasar los errores de control de Next (`unstable_rethrow`). El resto lo registra con `logRequestError` y responde 500 `unexpected`.
- `apps/console/src/components/builder/connection-page.tsx` (la clave) y `connector-parts.tsx` (los ajustes): `try/finally`, porque sus diálogos no se cierran mientras están ocupados.

**Recarga compartida**
- `apps/console/src/lib/reload-page.ts`: es la recarga que antes tenía solo la bandeja. `components/inbox/reload.ts` la reexporta para que sus pruebas sigan sustituyéndola.

**Docs**
- `docs/console.md`, «Reglas que no se negocian»: una pestaña, una cuenta; las acciones no lanzan; «Reintentar» pide al servidor.

## Lo que no se migró

Quedan unos 30 componentes con `setBusy(true) … setBusy(false)` sin `finally`. Con `run()` ya no les llega un error del servidor. Solo seguirían ocupados ante un fallo de red del propio navegador, o una versión anterior (que ahora avisa). Y sus diálogos se cierran con Escape o con la X.

## Verification

- **Navegador, consola local (2026-12-07)**:
  - Antes del arreglo: con la sesión cambiada en otra pestaña, A mezclaba cuentas y «Reintentar» no hacía ninguna petición.
  - Después: al cerrar sesión en B, A se recarga y va a `/login?from=/clients`; al entrar como otra persona en B, A se recarga y es de esa persona.
- **Pruebas nuevas**:
  - `tab-guard.test.tsx` (5): otra cuenta recarga; la misma no; una pestaña dormida recarga al volver al frente; una versión anterior avisa una vez.
  - `actions-run.test.ts` (3): error de la API, error inesperado sin el mensaje en el log, y `redirect()` que pasa.
  - `error-boundary.test.tsx`: «Reintentar» refresca antes de reiniciar.

## Ampliación del 2026-12-08: lo que falla en el navegador

Las puertas de UI de AU-1 lo encontraron. Con la llamada cortada en el navegador, «Crear enlace» del enlace del dueño se quedaba ocupado para siempre y sin aviso. Es la causa que la sección anterior deja fuera: `run()` solo cubre lo que falla en el servidor.

Lo que rechaza la promesa en el navegador, según el `server-action-reducer` de Next 16.2:
- sin respuesta (`fetch` rechaza);
- una respuesta que no es de la acción, por ejemplo una página 502 o 504 del borde («An unexpected response was received from the server»);
- una pestaña de un despliegue anterior (`UnrecognizedActionError`).

**Arreglo**
- `apps/console/src/lib/settle-action.ts`: `settleAction(llamada)`. Convierte el rechazo en `{ok: false, status: 0}`, con código `unreachable` o `stale_build`, y la rama `!res.ok` de quien llama lo dice y libera el botón.
  - `stale_build` avisa también a `TabGuard`, que ofrece recargar.
  - `redirect()` y `notFound()` pasan (`unstable_rethrow`).
- Lo usa `owner-link-panel.tsx` al crear y al revocar.

**Pendiente**
- Unos 30 componentes siguen con `setBusy(true) … setBusy(false)` sin `finally` ni `settleAction`. El arreglo es el mismo en cada uno: envolver la llamada.

**Pruebas**
- `settle-action.test.ts` (4): pasa lo que contestó la acción; sin red o con respuesta ajena es `unreachable`; una versión anterior es `stale_build` y avisa; `redirect()` pasa.
- `agent-channels.test.tsx`: crear y revocar sin respuesta lo dicen y liberan el botón. Se vio en rojo antes del arreglo.
- Navegador (puertas de AU-1): con la acción abortada, «No se pudo hacer. Inténtalo de nuevo.» con `role=alert` y el botón habilitado.
