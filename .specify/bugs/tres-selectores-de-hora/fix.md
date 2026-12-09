# Bug Fix: tres formas distintas de elegir una hora

- **Slug**: tres-selectores-de-hora
- **Date**: 2026-12-07

## Changes

**`packages/ui/src/components/time-field.tsx`**
- El campo es un combobox de Base UI Autocomplete que admite texto libre.
- `step` es obligatorio.
- `timeSuggestions(step, …)` arma la lista:
  - aperturas, de «00:00» al último paso antes de «24:00»;
  - cierres (`allowEndOfDay`), de un paso a «24:00», sin dos «12:00 a. m.»;
  - una hora guardada que no cae en el paso conserva su sitio en la lista.
- `suggestionMatches` filtra con el mismo lector del campo. «3pm» deja las 15; «4» deja las 4 y las 16; «10:3» casa por cifras en 12 h y en 24 h.
- La hora actual sale centrada en la lista, que es lo único que se desplaza (no la página), y marcada.
- Elegir de la lista guarda sin pasar por la pregunta. Intro sobre una hora señalada la elige; sin señalada, se lee lo escrito, como antes.
- Escape devuelve el campo a la hora guardada.
- El campo apunta a su etiqueta con `aria-labelledby`: mientras la lista está abierta, Base UI oculta el resto de la página a los lectores de pantalla, la etiqueta incluida.

**Sitios que lo usan**
- Consola de partners: `shift-editor.tsx`, `hours-field.tsx` y `agent-settings-form.tsx` con `step={30}`; `new-schedule-sheet.tsx` con `step={15}`.
- Consola del cliente:
  - el `TimeSelect` de `hours-editor.tsx` pasa a `TimeField` con `step={30}`;
  - el de `capacity-settings.tsx`, con `step={15}`. Si una hora no cae en los pasos, lo sigue avisando `scheduleValid`.
- Panel: `business-hours-picker.tsx` usa `TimeField` en 24 h, porque el cliente aún no tiene país del que sacar su reloj.

**Limpieza**
- Se quitan `timeOptions` y `timeChoices` de `reservas/model/hours.ts`, con sus pruebas.

**Docs**
- `specs/091-horas-y-recordatorios/contracts/clock.md`: «Una sola forma de elegir la hora».

**Fuera, a propósito**
- «Sin avisos de noche» sigue siendo un desplegable. Elige entre unas pocas horas en punto que fija el servidor, y la API no acepta minutos ahí.
- Tampoco entra la app móvil.

## Verification

- `time-field.test.tsx`: 36 de 36, con 7 pruebas nuevas de la lista (pasos, cierre, hora fuera del paso, paso inválido, filtro, clic y teclado).
- Consola: las suites de reservas, negocio, alta de cliente, rutinas y ajustes del agente, 382 de 382. Las dos pruebas de Aforo pasan del desplegable a escribir y elegir.
- Navegador, consola local (horario de Flor y Encanto, 12 h):
  - la lista abre centrada en «9:00 a. m.» con su marca;
  - «10:3» deja «10:30 a. m.» y «10:30 p. m.», y ↓ con Intro guarda «10:30 a. m.»;
  - «4» y Tab cierran la lista y preguntan «¿Mañana o tarde?».

## Puertas de UI en navegador (2026-12-08)

Consola local con la base `nexus_au`, en Playwright con axe. Se probó en:
- Rutinas › Nueva rutina: una hoja, de 15 en 15 min, negocio a 12 h.
- Negocio › Horarios: en línea, de 30 en 30 min, con apertura y cierre.
- Un negocio a 24 h (Café Origen) y otro a 12 h (ADSL System).

**Estados**
- Ideal: lista abierta y centrada en la hora con su marca.
- Parcial: «3» pregunta «¿Mañana o tarde?» con dos botones.
- Vacío: lo que no coincide oculta la lista, no la deja vacía a la vista.
- Error: `role=alert` y `aria-invalid`.
- Cargando: no aplica, es síncrono.

**Entradas**
- «15:30», «9pm» y «9:15 a. m.» se entienden en los dos formatos.
- El cierre acepta «24:00» y «medianoche». La apertura rechaza «24:00».

**Comprobaciones**
- Teclado: ↓ abre, Intro elige y Escape cierra solo la lista. Tab y Shift+Tab cierran la lista y caen en el control de al lado.
- Foco: anillo de 2 px.
- Movimiento reducido: sin animación.
- Tamaños: 360 px, 200 % y texto un 30 % más largo, sin desbordes.

**Arreglado en las puertas:** axe daba `scrollable-region-focusable` (serio), porque desplazaba la caja de la lista (`role=presentation`). Ahora desplaza el propio `listbox` (`data-slot="time-field-options"`), al que el campo llega con ↑/↓.

**Aceptado:** `aria-hidden-focus` (serio) con la lista abierta fuera de un modal. Base UI marca `aria-hidden` el resto de la página mientras la lista está abierta, y es lo mismo que hace el `Combobox` compartido. No llega a ser una barrera: Tab y Shift+Tab cierran la lista antes de llegar a nada oculto, comprobado en las dos pantallas.

**Para saber**
- ↓ empieza por la primera hora del día, no por la marcada. Base UI no deja elegir la resaltada al abrir.
- El `Combobox` compartido (`combobox.tsx`) desplaza su caja igual que lo hacía esta lista, y dará el mismo aviso de axe: no se tocó.

**No cubierto en navegador:** la consola del cliente (Reservas), el panel y, a 360 px y 200 %, las demás pantallas de la consola con `TimeField` (hoja «Nueva rutina», ajustes del agente, capacidad, alta de cliente). Usan el mismo componente en otro contenedor.
