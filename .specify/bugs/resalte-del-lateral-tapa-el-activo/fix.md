# Bug Fix: el resalte del lateral tapa la sección activa

- **Slug**: resalte-del-lateral-tapa-el-activo
- **Date**: 2026-12-07

## Changes

- `apps/console/src/components/shell/sliding-lens.tsx`: en `place()`, sin activo, `placed = false`.
- `apps/console/src/components/shell/__tests__/sliding-lens.test.tsx`: caso nuevo «si el activo desaparece y vuelve, la lente vuelve a quedar debajo». Comprueba la marca, la opacidad, que la lente vuelve a su sitio y que no viaja desde donde se ocultó. El simulacro de `requestAnimationFrame` llama al fotograma en una microtarea, como uno de verdad.

## Verification

- Antes del arreglo, la prueba nueva falla: la lente se ve (opacidad 1) y el contenedor no tiene `data-lens-ready`.
- Después, `sliding-lens.test.tsx` y `console-shell-v2.test.tsx` pasan: 18 de 18.
