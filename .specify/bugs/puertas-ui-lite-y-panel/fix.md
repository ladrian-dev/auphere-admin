# Bug Fix: puertas de UI de la consola lite (Reservas) y del panel

- **Slug**: puertas-ui-lite-y-panel
- **Fixed**: 2026-12-09
- **Assessment**: ./assessment.md
- **Status**: applied

## Summary

Seis arreglos, cada uno en su origen:

- Ajustes de Aforo lee los bloqueos que la API sirve de una vez (61 días, no 90).
- La alerta de coste del panel vuelve a tener etiqueta.
- Los avisos hablan el idioma de la aplicación.
- El interruptor y la casilla pintan el anillo de foco del sistema.
- `ConfirmDialog` devuelve el foco a lo que lo abrió.

Los cuatro últimos viven en `@nexus/ui`, así que valen para la consola y el panel a la vez.

## Changes

| File | Change | Notes |
|------|--------|-------|
| `apps/console/src/components/reservas/model/dates.ts` | modified | `BLOCKS_AHEAD_DAYS = 61`, con el porqué (`MAX_RANGE_DAYS` de la API) |
| `apps/console/src/app/(console)/reservas/read.ts` | modified | usa la constante compartida; quita sus 90 |
| `apps/console/src/components/business/sections/reservas-model.ts` | modified | usa la misma constante; el comentario ya no da por buenos los 90 |
| `apps/console/src/app/(console)/reservas/__tests__/page.test.ts` | added test | Ajustes de Aforo pide 61 días y no da errores de lectura |
| `apps/admin/src/app/(dashboard)/tenants/new/wizard-form.tsx` | modified | `FormControl` sobre el `<Input>` de «Alerta de costo», no sobre su marco |
| `packages/ui/src/components/ui-copy.tsx` | modified | palabra nueva `notifications` («Notifications» por defecto) |
| `packages/ui/src/components/sonner.tsx` | modified | `closeButtonAriaLabel` y `containerAriaLabel` desde `useUiCopy()` |
| `apps/console/src/i18n/messages.ts` | modified | `ui.notifications`: «Avisos» / «Notifications» |
| `apps/console/src/app/layout.tsx` | modified | pasa `notifications` a `UiCopyProvider` |
| `apps/admin/src/app/layout.tsx` | modified | `notifications: "Avisos"` en `UI_COPY` |
| `apps/mobile/src/i18n/lite.gen.ts` | regenerated | `pnpm --dir apps/mobile gen`: la app copia el prefijo `ui.` |
| `packages/ui/src/components/__tests__/sonner.test.tsx` | added test | la región y la «×» llevan la copia de la aplicación |
| `packages/ui/src/components/switch.tsx` | modified | sin `outline-none`, que anulaba `focus-visible:outline-2` |
| `packages/ui/src/components/checkbox.tsx` | modified | sin `outline-none`; anillo del sistema además del borde |
| `packages/ui/src/components/__tests__/input-focus.test.tsx` | added test | `Switch` y `Checkbox` conservan el anillo, como `Input` |
| `packages/ui/src/components/confirm-dialog.tsx` | modified | «Cancelar» se enfoca con `initialFocus` (base-ui), no con `autoFocus` |
| `packages/ui/src/components/__tests__/confirm-dialog.test.tsx` | added test | el foco empieza en «Cancelar» aunque haya un campo antes; vuelve a lo que abrió el diálogo con Esc y con «Cancelar» |

## Tests

Todas se vieron en rojo antes del arreglo:

- `page.test.ts`: «expected 90 to be 61».
- `sonner.test.tsx`: «expected 'Notifications alt+T' to match /^Avisos /».
- `input-focus.test.tsx`: la clase del interruptor y la de la casilla llevaban `outline-none`.
- `confirm-dialog.test.tsx`:
  - las dos pruebas de devolver el foco fallaban con el `autoFocus`;
  - la del campo para escribir fallaba al quitar `initialFocus`, así que comprueba que la propiedad
    llega a base-ui.

Una prueba que se escribió y se quitó: «Volver» en «Cancelar la reserva» devuelve el foco a la
reserva de la agenda. Pasaba también sin cambiar nada (base-ui recurre a su lista de elementos
enfocados antes), así que no fijaba ningún arreglo, y se deshizo el cambio equivalente en
`reservas/cancel-dialog.tsx`.

## Abierto

- **Otros `autoFocus` dentro de un popup de base-ui.** Son el mismo patrón que rompía
  `ConfirmDialog`, pero ninguno se vio fallar en las puertas y no se tocan. Candidatos, sin
  comprobar uno a uno:
  - `apps/admin/src/app/(dashboard)/tenants/[id]/access/phones-list.tsx:168`;
  - `apps/console/src/components/money/assign-dialog.tsx` (300 y 526);
  - `apps/console/src/components/inbox/saved-replies.tsx:172`;
  - `apps/console/src/components/support/annotation-editor.tsx:280`;
  - `apps/console/src/components/reservas/cancel-dialog.tsx:137`, que hoy devuelve bien el foco
    gracias a la lista de base-ui.

  Una regla de lint que prohíba `autoFocus` en archivos que montan `Dialog` o `Sheet` cerraría la
  clase entera; queda para otra tanda.
- **El campo de la paleta (⌘K) sin anillo**: decisión anotada en `assessment.md`.
- **Un bloqueo más allá del día 62** no aparece en la lista de Ajustes hasta que se acerca (como en
  Negocio).
