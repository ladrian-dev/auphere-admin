# Tareas: una etiqueta nunca se parte letra a letra junto a un valor largo (094)

Hotfix. Es el único plan de ejecución.

- [X] T001 Pruebas en rojo el 2026-12-04 sobre `main` (`075687af`): `v13-ajustes-pantalla.test.tsx` («Negocio» sin `flex: 1` y el nombre del negocio con tope del 55 %, a la derecha y sin `numberOfLines`) y `group.test.tsx` (lo mismo en `Row` con «Demo de Mantenimiento y Reparación»). _Requisitos: 1.1, 1.2_
- [X] T002 `ui/label-value.ts` con la regla; `Line` (Ajustes) y `Row` (grupos) la usan; `Row` apilado deja el valor a todo el ancho. _Requisitos: 1.1, 1.2, 1.3_
- [X] T003 Revisión del resto de filas con etiqueta y valor en la app: ninguna otra parte palabras. _Requisitos: 1.1_
- [X] T004 `pnpm verify` en verde el 2026-12-04: 1054 pruebas, typecheck, lint y generados.
- [ ] T004b La fila vista en un teléfono con un nombre de negocio largo. _Requisitos: todos_
- [ ] T005 Build de producción (versión de parche) y subida a Play; fusionar `main` en `develop` después, como con las hotfixes anteriores. _Requisitos: todos_
