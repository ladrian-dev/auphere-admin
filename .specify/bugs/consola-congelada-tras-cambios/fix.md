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

Quedan unos 30 componentes con `setBusy(true) … setBusy(false)` sin `finally` (eran 359 llamadas: ver «Segunda ampliación»). Con `run()` ya no les llega un error del servidor. Solo seguirían ocupados ante un fallo de red del propio navegador, o una versión anterior (que ahora avisa). Y sus diálogos se cierran con Escape o con la X.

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

**Pendiente** (se cerró después, en la segunda ampliación de abajo)
- Lo que se contó como «unos 30 componentes» con `setBusy(true) … setBusy(false)` sin `finally` era solo la forma más visible. Las llamadas directas a acciones desde el navegador son 359, en 140 archivos.

**Pruebas**
- `settle-action.test.ts` (4): pasa lo que contestó la acción; sin red o con respuesta ajena es `unreachable`; una versión anterior es `stale_build` y avisa; `redirect()` pasa.
- `agent-channels.test.tsx`: crear y revocar sin respuesta lo dicen y liberan el botón. Se vio en rojo antes del arreglo.
- Navegador (puertas de AU-1): con la acción abortada, «No se pudo hacer. Inténtalo de nuevo.» con `role=alert` y el botón habilitado.

## Segunda ampliación del 2026-12-08: todas las llamadas del navegador

Luis lo pidió («Sí, extiéndelo»). Plan, escrito antes de tocar código:

1. `reportIfStaleBuild` pasa a `lib/stale-build.ts`, para que `settleAction` (que usarán 140 archivos) no dependa de un componente del marco.
2. Regla de lint local de la consola, `console/settle-server-actions`. Una llamada a una función importada de un módulo `"use server"` tiene que ir dentro de `settleAction(...)`. Se salta los módulos `"use server"` y `server-only`. Tiene corrector: es a la vez la guarda contra regresiones y el codemod, corrido una vez con solo esa regla.
3. A mano, las acciones que llegan por props (la tabla de conocimiento, Meta, reservas, contactos, teléfonos de lite, comentarios, rutinas), que la regla no ve.
4. `tsc` señala las acciones que no devuelven `{ok}`; se arreglan a mano, sin `as`.
5. Revisión de los sitios donde envolver silencia un fallo que antes se veía: resultado descartado, cargas que solo leen `res.ok`, `try/catch` que deshace algo y transiciones que caían al error boundary con «Reintentar».
6. Formularios de auth y de `connect/`, a mano: redirigen. Entrar y salir una vez en el navegador.
7. Consola entera: vitest, tipos, lint y `next build`.

### Resultado

- **Regla y corrector.** `apps/console/eslint/settle-server-actions.mjs`, en `eslint.config.mjs` como `error` para `src/**` salvo pruebas. Ve importaciones con nombre, por defecto y de espacio de nombres, y la llamada a través de `??` o `?:` (`(upload ?? uploadKnowledgeAction)(fd)`). Su prueba (`lib/__tests__/settle-server-actions-rule.test.ts`) corre `RuleTester` contra un módulo `"use server"` real de la consola. `eslint --fix` con solo esa regla envolvió 359 llamadas en 135 archivos; hoy hay 371 llamadas envueltas en 139 archivos.
- **A mano**, donde la acción llega por props o por un alias que la regla no ve: la tabla de conocimiento (restaurar, reindexar, quitar), `ads-report`, `lite-phones-view`, `agent-channels`, `schedule-actions`, `staff-calendars` y el mapa `OWNER_LINK_ACTIONS` de `owner-link-panel`.
- **Contrato de dos acciones de sesión.** `signOutAction` devuelve `{ ok: true }` y `googleStartAction` `{ ok: true, url } | { ok: false }` (antes `void` y `string | null`). Las cuatro salidas de sesión (menú de perfil, menú de usuario, aviso de caducidad y `/no-access`) avisan y no van a `/login` si la llamada no llegó: la cookie sigue ahí.
- **Formularios de entrada** (entrar, alta, terminar alta, recuperar, restablecer, aceptar invitación, conectar WhatsApp): `settleAction(…, () => ({ ok: false, reason: "error" }))`, con lo que una llamada sin respuesta cae en el mismo texto que un fallo del servidor.
- **`message` traducido.** El fallo de `settleAction` lleva «No se pudo hablar con el servidor.» (o «Could not reach the server.») porque unas 43 pantallas pintan `res.message` tal cual. Lo que lanzó el navegador queda en `info.cause`. Si el despliegue cambió, `code: "stale_build"` y el aviso de recargar de `TabGuard`.
- **Sitios que podían callar un fallo**, revisados uno a uno: los 30 `try/catch` ya trataban `!res.ok`; reservas traduce `status 0` al mismo texto que pintaban sus `catch`; dos reintentos que caían al error boundary (`business-sections`, `client-access-view`) ahora avisan con un toast; las llamadas que se disparan sin esperar (marcar leído, descartar subida) no necesitan aviso.
- **Navegador**, con los servidores del worktree y las llamadas de acciones cortadas: cerrar sesión avisa y se queda en `/`; crear una clave avisa, el botón vuelve y el diálogo guarda lo escrito. Sin cortar, salir lleva a `/login` y entrar a «Hola, Luis». Entrar con la red cortada no se probó en el navegador; lo cubre la prueba de `asFailure`.
- **Lo que el plan nombraba en el paso 3** (Meta, contactos, comentarios) era una suposición. Un barrido de toda referencia a una acción `"use server"` que no es una llamada, en `.tsx` y `.ts`, dio solo los sitios de arriba, todos envueltos donde se llaman. No hay `useActionState`, `formAction` ni `<form action>` con acciones.
- **En el servidor.** Ninguna llamada envuelta corre en el servidor: el único archivo sin `"use client"` es un hook de React Query que solo importan componentes cliente. Pero la regla pediría envolver la próxima llamada de un componente de servidor. Allí `settleAction` deja pasar el error tal cual (`typeof document === "undefined"`), con su prueba en entorno `node`.
- **Comprobado:** `verify.sh lint` y `verify.sh js` en verde; consola 3056 pruebas en 320 archivos. `/cso` en modo diff, sin hallazgos. Tras la guarda del servidor, lint, tipos y las pruebas de `settleAction` y de la regla, otra vez en verde.
- **Fuera:** el panel (`apps/admin`) no tiene la regla. Y las ~43 pantallas que pintan `res.message` de un fallo del servidor siguen igual (principio III); es otro arreglo.
