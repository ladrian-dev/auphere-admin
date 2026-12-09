# Bug Assessment: la consola se queda congelada y en blanco

- **Slug**: consola-congelada-tras-cambios
- **Created**: 2026-12-07
- **Source**: ticket AU-5 del panel (2026-12-04 13:13 UTC): la consola se queda congelada y en blanco. Abierto por Auphere Internal Partner. Luis pidió investigar a fondo: refrescos, logs, etc.
- **Verdict**: valid (reproducido en local)
- **Severity**: high: la pantalla miente sobre qué cuenta está activa.

## Lo que dicen los logs (solo lectura, 2026-12-07)

**Fuentes consultadas**
- Vercel (`auphere-console`, unos 30 días de retención).
- CloudWatch `/nexus/prod/api` (90 días).
- Eventos de ECS.

**El 4-dic**
- No hubo ningún despliegue entre las 11:02 y las 14:18 UTC. El ticket se abrió a las 13:13.
- Ningún 5xx, ningún 401 ni fallo de autenticación de la consola, ningún `level=error` del partner.
- Skew Protection **está activada** (12 h), y ninguna petición la sirvió un despliegue antiguo.

**Ese día, el mismo navegador**
- Seis ciclos de cerrar sesión y entrar con otra cuenta: el dueño por Google y la cuenta del cliente por contraseña.
- A las 11:13:52, la API respondió 404 a `/console/clients/barberia-demo-app-review` y a `/panel`. Las pedía una pestaña abierta de un partner mientras la sesión ya era de otro.
- A las 11:14:07, cerrar sesión y volver a entrar lo arregló.
- A las 11:19, una pestaña vieja de partner pidió con la sesión del cliente y recibió 307.

**En la semana**
- Una pestaña de `/inbox` con una versión antigua repitió tres Server Actions inexistentes cada 5 minutos desde el 3-dic: 404 «Failed to find Server Action», entre 7 y 175 al día.

## Reproduction (local, 2026-12-07)

1. Pestaña A: la página de un agente de Luis (Ladrian Studio).
2. Pestaña B: cerrar sesión y entrar como el dueño de demo-usd.
3. En A, Clientes. El lateral sigue diciendo «Luis Matos · Propietario», pero la lista ya es la de demo-usd (vacía). «Nuevo cliente» ahí crearía el cliente en el otro partner.
4. En A, la miga del cliente de Luis: «No se pudieron cargar los clientes · Reintentar».
5. «Reintentar» no hace ninguna petición y el error sigue. Solo se sale recargando a mano.

## Root Cause

1. **Una cookie de sesión por navegador, un marco por pestaña.** Al cambiar de cuenta en una pestaña, las demás conservan su marco: lateral, persona y caché del router. Pero todo lo que piden ya va con la cuenta nueva.
2. **«Reintentar» no reintentaba.** `RouteError` llamaba a `reset()`, que vuelve a pintar el segmento con la respuesta que había fallado. Hace falta `router.refresh()` antes, que es lo que hace `unstable_retry` de Next 16.2.
3. **Una pestaña de una versión anterior no se recupera.** Pasadas las 12 h de Skew Protection, sus Server Actions ya no existen y Next lanza `UnrecognizedActionError`. La bandeja tragaba ese error en su reconexión (`.catch(() => undefined)`) y lo repetía cada 5 minutos.
4. **Botones ocupados para siempre.** `run()` relanzaba al navegador cualquier error que no fuera de la API. Los `setBusy(true) … setBusy(false)` sin `finally` se quedaban ocupados: hay 34 componentes con ese patrón. En dos de ellos, además, el diálogo no se cierra mientras está ocupado.

## Descartado

- **Despliegues de la API o de la consola durante el ticket**: no hubo ninguno.
- **5xx al refrescar**: no hubo.
- **`global-error.tsx`**: `app/error.tsx` ya recoge todo lo que hay bajo el layout raíz, y el layout no falla si la API no responde (`resolvePrincipal().catch`).
- **Un bloqueo de CSP** al cargar el trozo de `loading.tsx`: se vio solo en desarrollo, durante recargas en caliente. La regla es la misma en producción, y allí la navegación funciona a diario.

## Proposed Remediation

- **Cada pestaña sabe para qué cuenta se pintó.** Se guarda un hash en `localStorage`. Si otra pestaña lo cambia (evento `storage`) o la pestaña vuelve al frente con otro valor (`visibilitychange`), se recarga.
- **«Reintentar» refresca del servidor** y después reinicia el segmento.
- **Una versión anterior lo dice** y ofrece recargar, una vez, aunque quien llamó capture el error.
- **`run()` no lanza.** Responde 500 `unexpected` y deja su línea en el log. Siguen pasando solo los errores de control de Next (`redirect`, `notFound`).
- **`try/finally`** en los dos diálogos que no se cierran mientras están ocupados.
