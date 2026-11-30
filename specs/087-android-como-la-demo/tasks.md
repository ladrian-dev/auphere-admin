# Tareas: Android como la demo, primer lote

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)

## Fase 1 — Tests en rojo

- [x] T001 (sustituida por T040) ~~`__tests__/tabs.test.tsx`: `tabBarAndroid` da fondo `card`, indicador `highlightSoft`, activo `primaryText`, inactivo `mutedForeground` y etiquetas `labeled`, en claro y en oscuro. _Requisitos: 1.1, 1.2, 1.3_
- [x] T002 (sustituida por T040) ~~`__tests__/tabs.test.tsx`: en iOS `tabBarAndroid` no se aplica (devuelve `undefined`). _Requisitos: 1.4_
- [x] T003 `__tests__/reservas-barra.test.tsx`: en Android la cabecera tiene «Nueva reserva», el menú y Ajustes, y no existe `fab-new`. _Requisitos: 2.1, 2.2_
- [x] T004 `__tests__/reservas-barra.test.tsx`: sin conexión, «Nueva reserva» no está en la cabecera. _Requisitos: 2.4_
- [x] T005 `__tests__/sign-in.test.tsx`: el titular es «Ningún cliente sin respuesta». _Requisitos: 3.1_
- [x] T006 `__tests__/sign-in.test.tsx`: tras desplazar la pantalla aparece la banda de la barra de estado (`status-scrim`). _Requisitos: 3.2_

## Fase 2 — Implementación

- [x] T010 (sustituida por T041) ~~`src/lib/modules.ts`: `tabBarAndroid(os, colors)`. _Requisitos: 1.1–1.4_
- [x] T011 (sustituida por T041) ~~`src/app/(app)/_layout.tsx`: pasar sus valores a `NativeTabs`. _Requisitos: 1.1–1.3_
- [x] T012 `src/features/reservas/screen.tsx`: «Nueva reserva» en la cabecera de Android, fuera del flotante. _Requisitos: 2.1–2.4_
- [x] T013 `src/i18n/v13-entrar.{es,en}.ts`: titular. _Requisitos: 3.1_
- [x] T014 `src/app/sign-in.tsx`: banda de la barra de estado y cabecera más baja. _Requisitos: 3.2, 3.3_

## Fase 3 — Cambio de tema (prueba técnica)

- [x] T020 Reproducir en el Honor: arranque en oscuro, paso a claro, Bandeja y Reservas. _Requisitos: 4.1_
- [ ] T021 Probar la opción A del plan con un build de desarrollo. _Requisitos: 4.1, 4.2_
- [ ] T022 Si A no basta, medir B y C y llevarlas al owner. _Requisitos: 4.2_
- [ ] T023 Repetir en un segundo Android sin capa del fabricante. _Requisitos: 4.1_

## Fase 4 — Comprobación

- [x] T030 `pnpm verify` en verde.
- [ ] T031 Capturas en el Honor, en claro y en oscuro: barra, Reservas, Entrar con y sin teclado. _Requisitos: 1–3_
- [x] T032 `docs/app-movil.md` al día en el mismo commit.

## Fase 5 — Android como la demo (enmienda del 2026-11-30)

- [x] T040 `__tests__/capsule-tabs.test.tsx`: nombres, pestaña elegida, lente, toque, insignia y búsqueda. _Requisitos: 5.1–5.4_
- [x] T041 `src/ui/capsule-tabs.tsx` y `src/app/(app)/_layout.tsx`: la cápsula con `expo-router/js-tabs` en Android. _Requisitos: 5.1–5.6_
- [x] T042 `src/app/(app)/bandeja/index.tsx`: `?buscar=` enfoca el buscador. _Requisitos: 5.3_
- [x] T043 `src/ui/header-group.tsx` en las cabeceras de las pestañas y de Reservas, con sus pruebas. _Requisitos: 6.1_
- [ ] T044 Medir la fluidez del desplazamiento con la cápsula en el Honor (perfilador de GPU). _Requisitos: 5.6_
- [x] T045 `__tests__/atender.test.tsx` en rojo y `src/features/inbox/thread/control.tsx`: la tarjeta de espera sin «Devolver al agente». _Requisitos: 8.1_
- [x] T046 `__tests__/android-como-la-demo-superficies.test.tsx`, `states.test.tsx` y `v13-revision-aa.test.tsx` en rojo; tokens `glassFill`, `glassShadow`, `lens`, `segTrack`, `segThumb` y `auroraA–C`. _Requisitos: 9.1–9.4_
- [x] T047 `src/theme/type.ts`: escala de la demo en Android. _Requisitos: 9.4_
- [x] T048 `src/ui/glass-surface.ts`, `capsule-tabs.tsx` (56 de alto) y `header-group.tsx`: vidrio. _Requisitos: 9.1_
- [x] T049 `src/ui/bits.tsx` (`Segmented`) y el selector Lista/Cuadrícula de Reservas: pastilla rellena. _Requisitos: 9.2_
- [ ] T050 `src/ui/aurora.tsx` está hecho y probado, pero aún no se pinta en ninguna pantalla: falta ponerlo detrás de la cabecera y del cuerpo de las pilas de pestañas (`screenLayout` y `headerBackground`) y dejar transparentes los fondos de `ScrollScreen`, Inicio, Bandeja, Reservas, ajustes y lista de espera. _Requisitos: 9.3_
- [ ] T051 Cabecera transparente con fundido de 18 dp sobre el contenido. _Requisitos: 9.5_
- [ ] T052 Ver G4, G6 y G7 en el Honor, en claro y en oscuro (no se ha comprobado aún en el teléfono). _Requisitos: 9.1, 9.2, 9.4_
