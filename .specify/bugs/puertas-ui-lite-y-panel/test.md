# Bug Verification: puertas de UI de la consola lite (Reservas) y del panel

- **Slug**: puertas-ui-lite-y-panel
- **Tested**: 2026-12-09
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

## Summary

Los seis arreglos tienen su prueba, vista en rojo antes del arreglo. Se repitieron las puertas
después de los bugs `panel-sin-settle-action` (el codemod tocó 84 archivos del panel) y
`mensaje-del-servidor-en-pantalla`: el panel, el aviso 412 y los diálogos de Servicios quedan con
axe 0, sin desbordamiento y con el foco dentro y de vuelta. Quedan abiertos los demás `autoFocus`
en diálogos (ver `fix.md`).

## Checks Performed

| Check | Command / Action | Result | Notes |
|-------|------------------|--------|-------|
| Ventana de bloqueos | `vitest run 'src/app/(console)/reservas/__tests__/page.test.ts'` | pass | en rojo antes: «expected 90 to be 61» |
| Lo mismo, en el navegador | guion `explore` sobre Ajustes de carla (Aforo) | pass | ningún «Reintentar» y el bloqueo «Cena de empresa» en la lista; antes, el 422 `bad_range` de `GET blocks` dejaba la sección en error |
| Etiqueta de «Alerta de costo» | guion `admin`, axe sobre «Nuevo cliente» | 0 violaciones | antes, `label` sin control |
| Avisos en el idioma de la aplicación | `vitest run src/components/__tests__/sonner.test.tsx` en `packages/ui` | pass | en rojo antes: «Notifications alt+T» |
| Anillo del interruptor y la casilla | `vitest run src/components/__tests__/input-focus.test.tsx` | pass | en rojo antes: las dos clases llevaban `outline-none` |
| Foco de `ConfirmDialog` | `vitest run src/components/__tests__/confirm-dialog.test.tsx` | pass | en rojo antes con `autoFocus`; en el navegador, guion `archfocus`: Esc y «Cancelar» vuelven a «Archivar» |
| Panel tras el bug 2 | guion `admin` (repetido) | pass | axe 0 en claro y oscuro; sin desbordamiento a 360, 640, 1280, 1920 ni con +30 % de texto |
| Aviso 412 tras los bugs 2 y 3 | guion `toast412` (repetido) | pass | `aria-live="polite"`, «Cerrar» y «Recargar»; axe 0 en claro y oscuro |
| Diálogos de Servicios tras los bugs 2 y 3 | guion `valeria2` (repetido) | pass | 5 diálogos con axe 0, foco dentro, Tab no escapa, Esc cierra, anillo `solid/2px` |
| `verify.sh lint` y `verify.sh js` | `./scripts/verify.sh lint` y `./scripts/verify.sh js`, con los cuatro arreglos juntos | pass | lint «Todo verde», código 0. js, en la tercera ejecución sobre el árbol final: «Todo verde», código 0, sin línea «Errors»; `@nexus/ui` 549, consola 3208, panel 1144, companion-ui 190 y desktop 949 pruebas, y los dos `next build`. Las dos anteriores salieron con 1: la primera por un `.next/types` viejo del panel (la ruta `tickets/[id]`, hoy `tickets/[ref]`), la segunda porque cogió a medias el cambio del 409 y el 412 |
| `./scripts/verify.sh mobile` | por `lite.gen.ts` | pass | «Todo verde»: typecheck, lint, jest, generados al día y contrato OpenAPI |

## Falso positivo de la repetición

El guion marca `ol.toaster` a 360 px con el borde derecho en 369. Es la lista de sonner, una caja
fija y vacía que no hace scroll: la página no se desborda (`page=false`). El aviso de dentro, que
es lo que se ve, acaba en 337–338 px, y el guion no lo marca. Ya pasaba en la primera tanda
(`run-valeria.log`, `run-carla.log`).

## Output Excerpts

```text
$ GATES_ONLY=toast412 playwright test   # repetida tras los bugs 2 y 3
  412 valeria: {"text":"No se guardó: alguien cambió estos ajustes mientras tanto. …","live":"polite","buttons":["Cerrar","Recargar"]}
  axe 412 toast light valeria: 0
  axe 412 toast dark valeria: 0
  overflow 412 toast valeria 360 (w=360): page=false offenders=ol.toaster group r=369
  1 passed (10.5s)

$ GATES_ONLY=admin playwright test   # repetida tras el codemod del panel
  axe light 1280: 0
  axe dark 1280: 0
  overflow 360 +30% text (w=360): page=false
  axe admin wizard con lunes: 0
  1 passed (16.9s)
```

## Not verified

- Safari y Firefox: el guion corre en Chromium.
- Con un lector de pantalla de verdad. Lo que lee se dedujo de los roles y nombres accesibles
  (axe y Testing Library).
- Los `autoFocus` de la lista de `fix.md` («Abierto»), uno a uno.
