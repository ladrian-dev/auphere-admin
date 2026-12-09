# Bug Assessment: puertas de UI de la consola lite (Reservas) y del panel

- **Slug**: puertas-ui-lite-y-panel
- **Created**: 2026-12-09
- **Source**: encargo de la sesión de los tickets AU: pasar las puertas de UI en la lite (Reservas y
  Ajustes del cliente, con el aviso 412 nuevo y «Recargar») y en el panel (pantallas con TimeField y
  modales tocados), más lo que cambien los bugs `panel-sin-settle-action` y
  `mensaje-del-servidor-en-pantalla`
- **Verdict**: valid (seis fallos reales; dos falsos positivos descartados)
- **Severity**: high (uno deja Ajustes de Aforo sin bloqueos para todos los clientes)

## Report

> Pasar `ui-states-checklist`, `a11y-audit`, `responsive-audit` y `design-tokens`, en ese orden, sobre
> la lite y el panel. Arreglar lo que salga en rojo.

## Cómo se pasaron las puertas

Consola (`:3110`), panel (`:3100`) y API (`:8000`) en local, sobre una base propia (`nexus_ui_au2`)
sembrada con `dev_seed_reservas_demo.py` (valeria@cultor.test en Servicios, carla@lafonda.test en
Aforo) y `seed_operator.py`. Playwright con `@axe-core/playwright` (wcag2a, wcag2aa, wcag21a,
wcag21aa, wcag22aa). Por pantalla:

- axe con tema claro y oscuro a 1280 px;
- desbordamiento a 1280, 360×780, 640×400 (equivale a zoom 200 %) y 1920×1080, y a 360 px con
  todo el texto un 30 % más largo;
- en cada diálogo: dónde empieza el foco, si Tab se escapa, si hay «Cerrar», si Esc cierra, a
  dónde vuelve el foco y qué anillo de foco se pinta;
- en cada TimeField: «9pm» → `21:00` y «21:30» → `21:30`;
- el aviso 412: dos pestañas sobre Ajustes, la segunda guarda lo viejo.

El guion no entra en el repo. Se guardó, con sus informes (`gates-*.txt`), fuera de él, en la
carpeta de notas de la sesión que hizo el encargo: `side-session-notes/local_5f8a1b73-…/
consola-tras-tickets-au-puertas/` (`gates.e2e.ts`, `lib.ts`, `gates.config.ts`). La contraseña la
leía de `.dev-login.local`, que ya no existe.

## Hallazgos

### 1. Ajustes de Aforo no carga los bloqueos (todos los clientes de Aforo)

`app/(console)/reservas/read.ts` pedía `GET …/reservas/blocks` de hoy a hoy + 90 días. La API
rechaza un rango de 62 días o más (`check_range`, `MAX_RANGE_DAYS = 62`) con un 422 `bad_range`, así
que Ajustes de carla salía con «Parte de la información no se pudo cargar» y sin bloqueos. Negocio
(la vista del partner, `reservas-model.ts`) ya leía 61, con un comentario que daba por buenos los 90
de la consola del cliente. Viene de dfee2b22 (2026-11-27). Ninguna prueba miraba la ventana.

### 2. «Alerta de costo» del panel sin etiqueta (axe: `label`, crítico)

En «Nuevo cliente» (`tenants/new/wizard-form.tsx`), `FormControl` envolvía el `<div>` con los
adornos «USD» y «/día», no el `<input>`. `FormControl` clona su hijo con el `id`, así que la
etiqueta y la descripción apuntaban al `<div>` y el campo numérico se quedaba sin nombre.

### 3. Los avisos hablan inglés al lector de pantalla

La «×» de cada aviso se anunciaba «Close toast» y la región «Notifications alt+T», en la consola y
en el panel: `sonner` trae esas palabras y el `Toaster` de `@nexus/ui` no le pasaba las de la
aplicación (`UiCopy`).

### 4. El interruptor (`Switch`) no pinta el anillo de foco

En el diálogo «Editar a Lucía» el foco llegaba al interruptor con `outline-style: none`. La clase
llevaba `outline-none` y `focus-visible:outline-2`. En Tailwind 4, `outline-none` deja
`--tw-outline-style` en `none` y `outline-2` dibuja con esa variable, así que juntas no pintan nada.
Es el mismo fallo que ya se corrigió en `Input` (spec 091; `input-focus.test.tsx`).

### 5. La casilla (`Checkbox`) solo cambia el color del borde

En «Nuevo cliente» del panel, «Lunes abierto» tomaba el foco cambiando su borde de 1 px a `--ring`:
`outline-none` y ningún anillo. No llega al anillo de ≥ 2 px que pide `tokens.css` y la regla del
workspace.

### 6. Al cerrar una confirmación, el foco cae en `<body>`

«Archivar a Lucía» y «Archivar Corte» en Ajustes, y «Archivar…» del panel: con Esc, con «Cancelar»
o con «Archivar», el foco acababa en `<body>`, con ratón y con teclado. La causa está en
`ConfirmDialog` (`@nexus/ui`). «Cancelar» tomaba el foco con `autoFocus`, y React enfoca ese botón
mientras monta el diálogo, antes del efecto en el que base-ui guarda qué tenía el foco al abrir
(`FloatingFocusManager`, `elementFocusedBeforeOpen`). base-ui guardaba, pues, el propio «Cancelar».
Al cerrar, ese botón ya no existe y no queda a dónde volver. Los diálogos sin `autoFocus` («Editar
a Lucía») sí devolvían el foco. Afecta a todas las confirmaciones de consola y panel.

## Falsos positivos descartados

- **Contraste de «Recargar» en el aviso 412** (axe `color-contrast`, serio): sale solo si axe mide
  durante la animación de entrada. Con el aviso asentado da 0, en claro y en oscuro. El oscuro queda
  justo por encima de 4,5:1 (≈ 4,6:1).
- **El foco «se escapa» de «Apuntar a alguien»**: un paso por un `<span>` de 1×1, la guarda de foco
  de base-ui. Seguido Tab a Tab, el ciclo no sale del diálogo (nombre, teléfono, servicios,
  personas, fecha, «Cancelar», «Cerrar» y vuelta al nombre).

## Lo que pasó limpio

- Lite (valeria en Servicios, carla en Aforo): agenda, lista de espera y Ajustes con axe 0, en
  claro y en oscuro; sin desbordamiento en ningún ancho ni con el texto un 30 % más largo; los
  diálogos «Nueva reserva», «Apuntar a alguien», «Horario del negocio», «Editar a Lucía», «Archivar
  a Lucía», «Editar Corte», «Añadir persona», «Conectar el calendario de Lucía» y «Cancelar la
  reserva» con axe 0, foco dentro y Esc que cierra.
- TimeField (horario del negocio, turnos de Aforo, horario del panel): «9pm» → `21:00` y «21:30» →
  `21:30`, de 112–128×32–36 px. El botón del desplegable es `aria-hidden` y `tabIndex={-1}` a
  propósito: el campo ya se abre con ↓.
- Aviso 412 (dos pestañas): `aria-live="polite"`; «Recargar» se alcanza con Alt+T y recarga; a 360
  px el aviso cabe (borde derecho en 337–338 px).
- Cerrar «Cancelar la reserva» abierta desde la agenda devuelve el foco a la reserva de la agenda.
- Panel: «Nuevo cliente», clientes, menú de acciones y paleta (⌘K) con axe 0 y sin desbordamiento.

## Decisiones tomadas sin Luis

- **Ventana de bloqueos de 61 días también en la consola del cliente**, igual que Negocio, en vez
  de leer en dos tandas. Un bloqueo puesto desde la agenda más allá del día 62 se ve en la agenda de
  ese día, pero no en la lista de Ajustes hasta que se acerca. Ya era así en Negocio.
- **El campo de la paleta (⌘K) se queda sin anillo**: es el único control del diálogo, tiene el
  cursor de texto y el diálogo entero marca dónde está el foco. Se anota y no se toca.
- **No se cambian los demás `autoFocus` dentro de diálogos.** Solo se corrige el que se vio fallar
  (`ConfirmDialog`). Los demás quedan abiertos (ver `fix.md`).

## Possible Remediation

1. Una sola constante `BLOCKS_AHEAD_DAYS = 61` en `components/reservas/model/dates.ts`, con el
   porqué. La usan `read.ts` y `reservas-model.ts`, y se fija con una prueba de la página.
2. `FormControl` directamente sobre el `<Input>` de la alerta de coste.
3. El `Toaster` lee `useUiCopy()`: `closeButtonAriaLabel = close` y `containerAriaLabel` de una
   palabra nueva, `notifications` («Avisos»), en consola y panel.
4. y 5. Quitar `outline-none` de `Switch` y de `Checkbox`, y darle a la casilla el anillo del
   sistema. Mismas pruebas que `Input`.
6. `ConfirmDialog` empieza en «Cancelar» con `initialFocus` de base-ui, no con `autoFocus`.

## Related Specs

- `specs/043-reservas/` (Ajustes, bloqueos) y `specs/097-reservas-del-partner/` (Negocio)
- `specs/091-horas-y-recordatorios/` (TimeField, el anillo de `Input`)
- `specs/047-la-fabrica-de-agentes/` (R47.6, los avisos)
- Constitución, principio V (la pantalla no miente): una lista vacía porque falló la lectura no es
  «no hay bloqueos».
