# Bug Fix: pantallas antiguas dentro de la consola y «volver» que no vuelve

- **Slug**: navegacion-pantallas-antiguas-y-volver
- **Date**: 2026-12-07

## Changes

**Sin caída a la consola de antes**
- `apps/console/src/components/shell/console-frame.tsx` y `apps/console/src/app/(console)/clients/[ref]/data.ts`: si `/console/me` no responde, la versión es `v2` y la página dice su error. Solo un `v1` explícito de la API pinta la de antes.
- Se cambió a propósito, en vez de «un error en vez de caer a la v1»: el marco nuevo con el error de la página es ese error.
- `console-version.ts`: el comentario lo dice.

**«Volver»**
- `apps/console/src/components/shell/back-target.ts` (nuevo). Busca en la Navigation API la entrada anterior que sea otra pantalla de la consola (una pantalla con migas):
  - nunca sale de la consola;
  - salta los filtros y las pestañas;
  - cuenta el canal abierto (`?canal=`) como otra pantalla.
  - Sin esa entrada, o sin la API, devuelve `null`.
- `shell-back-button.tsx`: sigue siendo un enlace a la miga anterior. Con un clic normal y una pantalla anterior, recorre el historial (`navigation.traverseTo`). La etiqueta dice «Volver a la pantalla anterior» o «Volver a {miga}».
- Esto cambia la decisión del 2026-10-28.

**Migas**
- `crumbs-v2.ts`:
  - las secciones salen de `NAV`, más las que no están en el menú;
  - Rutinas está entre estas últimas, porque main la saca del menú (d7350401);
  - Rutinas se lee «Rutinas › {cliente} › {rutina}»: las migas leen también la consulta (`?client=`).
- Rutinas (lista y detalle): anuncian sus nombres y llevan la flecha. El enlace «Volver a Rutinas» del detalle sobraba y se quitó, junto con su clave.

**Pestañas del agente en la dirección**
- `builder-model.ts`: `queryOfTab` y `tabOfQuery`. Las claves son las de los avisos, y Configuración tiene la suya (`build`).
- `agent-builder.tsx`: la pestaña elegida va en `?tab=` con `replaceState`, que no añade entradas.
  - Si hay que quitar `?canal=`, va por `router.replace`, que lleva ya la pestaña: un solo cambio de dirección.
  - Un `?tab=` nuevo manda sobre la pestaña pulsada antes.

**Enlaces a la consola nueva**
- Consola:
  - `knowledge-model.ts` y el copiloto: Negocio › Documentos y webs (`businessSourcesHref`, en `routes-v2.ts`).
  - Copiloto, «Herramienta»: `#agente-conectores`.
  - `quality-model.ts`: Conectores del agente; los canales sin agente, a la pestaña Agentes.
  - `connection-page.tsx`: sin agente, vuelve a la pestaña Agentes («Volver a los agentes»).
  - `channels/[channelId]`: con la nueva y sin agente, a la pestaña Agentes.
  - `playground/page.tsx`: con la nueva, a la Configuración del agente (`#agente-borrador`), al pedido o al principal; sin agentes, a la pestaña Agentes.
- API:
  - `services/attention.py`: los arreglos llevan a la pestaña Agentes. Cuando lo causa un solo agente, a su pestaña (`AGENT_FIXES`): Canales, o Avanzado para el tope.
  - `AgentFacts` lleva `agent_id`, que la regla no lee (`client_overview.py`).
  - `services/email_notices.py`: los avisos de modelos van a `/notifications`, y «falta conectar WhatsApp» a la pestaña Agentes.
  - El esquema no cambia (los `href` siguen siendo texto): la app móvil no se regenera.

**Pruebas**
- `crumbs-v2.test.ts`: Rutinas, y una prueba que recorre las carpetas de `(console)` y falla si una sección se queda sin migas.
- `back-target.test.ts` (nuevo), `agent-builder.test.tsx` (`?tab=` sin `pushState`).
- `test_attention.py`: el arreglo va al agente o a la lista.
- Se actualizaron las direcciones esperadas en las pruebas de copiloto, revisión, conocimiento, conexión, correos y layout.

**Docs**
- `docs/console.md`: el marco v1, «volver», las migas, `?tab=` y la tabla de las pantallas de antes.

## Lo que queda (para Luis)

- **Se quedan en la consola de antes** porque la nueva no las tiene. Todas siguen alcanzables.
  - Revisores de pagos, horario y mensaje fuera de horario del agente (`/agent`). Ninguna pantalla de la nueva enlaza a ellos.
  - Habilidades y catálogo del sector (`/capabilities`).
  - Prueba de envío (`/channels/diagnostics`).
  - Lista de conversaciones del cliente con sus filtros.
  - Lista de integraciones del cliente: la usan «Reconectar» de atención, la revisión sin agente y «Conectar» sin agente o en «Nuevo agente».
  - Medidor del prompt (`/knowledge`).
  - Teammate del cliente.
- **Correos que siguen yendo a pantallas de antes**: plantillas y canal (`/clients/{ref}/channels`) e integraciones. Necesitan saber de qué agente es cada cosa.

## Verification

- Consola: vitest entero, 318 archivos y 3038 pruebas en verde; `tsc` y ESLint de los archivos tocados, limpios.
- API: `verify.sh lint` (ruff y `mypy --strict`) en verde tras dar formato a la prueba nueva; `test_attention*`, `test_email_notices` y las de inicio y consola, en verde.
- `next build` de producción, en verde.
- Navegador, en desarrollo y con `next start` de producción, con el panel a la vista:
  - de Rutinas a un agente, la flecha vuelve a Rutinas sin añadir entradas;
  - «adelante» devuelve al agente en la pestaña que tenía;
  - recargar mantiene la pestaña;
  - el Playground antiguo redirige a la Configuración del agente;
  - abrir un canal y pasar a Conectores deja `?tab=connectors` y cierra el canal;
  - la flecha se salta las entradas del mismo agente.
- Con el panel del navegador oculto, la página no se hidrata hasta tocarla: React 19.2 espera a un fotograma para revelar lo que llega por streaming. Es del entorno de prueba, no de la consola.
