# Bug Verification: la consola enseña el mensaje de error del servidor tal cual

- **Slug**: mensaje-del-servidor-en-pantalla
- **Tested**: 2026-12-09
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

## Summary

`actionErrorText` ya no devuelve el `detail` de la API: un 4xx sin frase propia dice qué clase de
rechazo fue. La regla de lint, en `error`, dio el inventario (78 avisos en 46 líneas de 21
archivos) y quedó a cero. Las dos excepciones citan a Meta dentro de una frase traducida y están
anotadas. Tipos, lint y suite de la consola en verde. La app móvil no cambia.

## Checks Performed

| Check | Command / Action | Result | Notes |
|-------|------------------|--------|-------|
| Prueba del traductor (rojo) | `vitest run src/lib/__tests__/action-error.test.ts` antes del arreglo | 10 rojos | «a human 4xx passes through» fijaba la fuga; se reescribió por estado |
| Prueba del traductor (verde) | la misma, tras el arreglo | 16 pasan | el 412 se separó del 409 después, y se vio en rojo antes de separarlo |
| Rechazo de Meta | `vitest run src/components/channels/__tests__/meta-refusal.test.ts` | 3 pasan | crear y borrar enseñan el motivo; nada más pasa por ahí |
| Inventario (rojo) | `pnpm exec eslint src -f json` en `apps/console` con la regla encendida | 78 avisos, 46 líneas, 21 archivos | todos `no-restricted-syntax` |
| Inventario (verde) | `pnpm exec eslint src --max-warnings 0` | código 0 | tras traducir los sitios y anotar las dos excepciones |
| Prueba de la regla | `vitest run src/lib/__tests__/server-message-lint.test.ts` | 5 pasan | vista en rojo (4 de 5) con la regla en `off` |
| Tipos de la consola | `pnpm exec tsc --noEmit -p tsconfig.json` | código 0 | `SectionError` y `act()` de `team-lists` pasaron a llevar `status` |
| Suite de la consola | `pnpm exec vitest run` en `apps/console` | 1 rojo → 0 | `template-composer` esperaba el rechazo de Meta: ahora es la excepción `metaRefusal` |
| Lecturas que la regla no nombra | `grep` de `\w+\.message` en `src` | revisadas | ver «Revisado y fuera» en `fix.md` |
| App móvil | `pnpm --dir apps/mobile gen` | sin cambios | las claves nuevas no casan con `common.error.backend` |
| `verify.sh lint` y `verify.sh js` | `./scripts/verify.sh lint` y `./scripts/verify.sh js`, con los cuatro arreglos juntos | pass | lint «Todo verde», código 0. js, en la tercera ejecución sobre el árbol final: «Todo verde», código 0, sin línea «Errors»; `@nexus/ui` 549, consola 3208, panel 1144, companion-ui 190 y desktop 949 pruebas, y los dos `next build`. Las dos anteriores salieron con 1: la primera por un `.next/types` viejo del panel (la ruta `tickets/[id]`, hoy `tickets/[ref]`), la segunda porque cogió a medias el cambio del 409 y el 412 |

## Output Excerpts

```text
$ pnpm exec vitest run src/lib/__tests__/action-error.test.ts   # antes del arreglo
     × the API's raw JSON never reaches a person
     × a 400 never shows the API's detail
     ...
     × a 418 never shows the API's detail
      Tests  10 failed | 5 passed (15)

$ pnpm exec vitest run src/lib/__tests__/server-message-lint.test.ts   # con la regla en "off"
     × rejects a toast
     × rejects a toast's description
     × rejects an error state
     × rejects any read of a result's message
      Tests  4 failed | 1 passed (5)
```

## Not verified

- **Las pantallas de este bug, en el navegador.** Las puertas que se repitieron (bug
  `puertas-ui-lite-y-panel`) pasan por el panel, el aviso 412 y los diálogos de Servicios, y
  ninguna por los 21 componentes de este bug. El aviso, donde acaba la mayoría de las frases, se
  pasó con una frase más larga que las nuevas (la del 412, a 360 px y con axe 0). Los sitios donde
  la frase va dentro de la página no se recorrieron:
  - el campo de referencia del alta de cliente;
  - el correo de «Invitar»;
  - el error de la paleta (⌘K);
  - los errores de lista de avisos, máquinas y Conocimiento.

  El texto lo fijan las pruebas.
- Contra una API de verdad: los estados se simularon en las pruebas.
