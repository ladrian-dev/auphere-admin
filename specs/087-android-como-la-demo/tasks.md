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
- [x] T050 La aurora detrás de la cabecera (`headerBackground` → `AuroraGround`) y del cuerpo (`screenLayout` → `AuroraScreen`) de las cuatro pilas de pestañas; las pantallas leen `useScreenGround()` y no pintan fondo encima. Vista en el Honor en claro. _Requisitos: 9.3_
- [x] T051 Fundido de 18 dp bajo la cabecera (`HeaderFade`, máscara SVG sobre el fondo y la aurora). Visto en el Honor al desplazar, en claro y en oscuro. _Requisitos: 9.5_
- [x] T052 Vistos en el Honor: vidrio (subido a 92 % en los dos temas), segmentado y letra en claro y oscuro; sombra de los botones de cabecera quitada (salía cortada en cuadrado gris). La aurora y el fundido, vistos en claro y en oscuro. _Requisitos: 9.1, 9.2, 9.4, 9.5_

## Revisión del owner del 2026-12-01 (Requisito 10)

- [x] T053 Pulsación contenida en los botones de icono (onda con límite, `foreground`) y engranaje para Ajustes. _Requisitos: 10.1, 10.2_
- [x] T054 Ajustes: persona en su tarjeta, Negocio y Rol en filas compactas (`Line`), interruptor de la demo (`ui/toggle.tsx`), Apariencia (Sistema, Claro, Oscuro) e Idioma guardados en el teléfono (`lib/preferences.ts`). _Requisitos: 10.3_
- [x] T055 «Cerrar chats inactivos» en una fila que abre el selector con su explicación (`useActions` con `message` y `checked`). _Requisitos: 10.4_
- [x] T056 Inicio: quien espera, fijo y compacto sobre la barra en Android (`homeWaiting`, `WaitingCard pinned`). _Requisitos: 10.5_
- [x] T057 Bandeja: borde en todo el contorno de los grupos, búsqueda propia en Android (sin lupa en la cabecera; la abre el botón redondo), «Todos los canales» primero con icono y flecha, y la ficha elegida en menta (`chipOn`). _Requisitos: 10.6_
- [x] T058 Barra de pestañas casi opaca con filo claro y sombra amplia, nombre bajo el icono en todas (el owner probó el nombre solo en la activa y lo descartó) La Bandeja conserva su icono de bandeja (el de mensajes se probó y se descartó). _Requisitos: 10.7_
- [x] T059 Visto en el Honor en oscuro y claro: barra, Inicio con «Atender» fijo, Bandeja (filtros, bordes, búsqueda), Ajustes (filas, interruptores, selector, Claro, English y vuelta). _Requisitos: 10_
- [x] T060 Reservas: icono de filtros y menú desplegable bajo él con un icono por opción (`ui/dropdown.tsx`). Visto en el Honor. _Requisitos: 10.8_
- [x] T061 `ErrorBoundary` (`ui/crash-screen.tsx`) en la raíz, las pestañas y la conversación. _Requisitos: 11.1_
- [x] T062 `OfflineEmpty` en Inicio, Bandeja, Consumo, la conversación y la entrada (`me-gate`). _Requisitos: 11.2_
- [x] T063 Vibración al cambiar de pestaña, al elegir en el desplegable y al tirar para recargar; onda contenida en segmentados, pestañas, búsqueda e interruptores; el desplegable respeta «Reducir movimiento». _Requisitos: 11.3_
- [x] T064 La línea en directo espera a la red en lugar de reintentar sin conexión. _Requisitos: 11.4_
- [x] T065 `.catch` en enlaces, adjuntos, archivos y credencial de fotos. _Requisitos: 11.5_
- [ ] T066 Pendiente de decisión del owner: caché persistente (offline-first real), informe de fallos (Sentry u otro), 120 Hz en Android y medir el cambio de pestaña en una build de producción.
- [x] T067 La tarjeta fija de quien espera se cierra con su «X» (`onDismiss`, `pinnedKey`). _Requisitos: 10.5_
- [x] T068 Entrar: el líquido no se congela a 30 Hz (`APP_SLOW_FRAME_MS` 40) y la pantalla solo se desplaza si no cabe (`useScrollWhenNeeded`). _Requisitos: 11.6, 11.7_
- [x] T069 Bandeja: un botón «Filtros» con resumen y una hoja con Estado, Canal (logos) y Agente (`features/inbox/list/filters.tsx`). _Requisitos: 11.8_
- [x] T070 Onda de pulsación delante, recortada a la forma y translúcida (`ripple`) en botones, fichas, tarjetas y filas. Visto en Entrar y Google en el Honor. _Requisitos: 11.9_
- [x] T071 Búsqueda fuera de la barra: botón en la cabecera de la Bandeja junto a Ajustes; la barra con cuatro pestañas a todo el ancho y la lente con 4 dp de aire a cada lado. _Requisitos: 11.10_
- [x] T072 La pulsación de una pestaña ocupa la misma caja que la lente (cada pestaña con 4 dp de aire a cada lado). Visto en el Honor. _Requisitos: 11.10_
- [x] T073 Barra: lente al máximo (2 dp de separación), pulsación propia con la misma pastilla y animación de estiramiento (bordes a 180/240 ms). Visto en el Honor. _Requisitos: 11.10_
- [x] T074 Aurora con Skia (GPU) en lugar de SVG; pestañas sin desmontar; la lente se mueve solo con transformaciones. Cambio de pestaña en producción: de 450 ms a ~70 ms el peor fotograma. _Requisitos: 11.12_
- [x] T075 Cambio de tema: tema propio de la app (sin `Appearance.setColorScheme`), selector primero, cambio 120 ms después y velo del fondo anterior que se disuelve en 240 ms (`ThemeFade`). Grabado en el Honor: sin estados a medias. _Requisitos: 11.11_
- [x] T076 Hojas con 28 dp de radio arriba (`SHEET_RADIUS`). _Requisitos: 11.13_
- [x] T077 Bandeja: deslizar desde 28 dp (`SWIPE_START`) y toque que se movió más de 10 dp no abre el chat (`TAP_SLOP`), con 90 ms antes de marcar la pulsación. _Requisitos: 11.14_
- [x] T078 Mes: solo hoy en negro; sin botón «Hoy» en día, semana y mes. Visto en el Honor. _Requisitos: 11.15_
- [x] T079 Hojas: fondo oscuro a pantalla completa detrás de las esquinas, con fundido, y la hoja sube (`motion/sheet-in.ts`). _Requisitos: 11.16_
- [x] T080 Reservas: título del día sin «· hoy». _Requisitos: 11.17_
- [x] T081 Inicio: la tarjeta de espera, con su «X», encima de «Lo último en la Bandeja»; deja de ir fija sobre la barra. _Requisitos: 10.5_
- [x] T082 Controles segmentados con la pastilla deslizante y la pulsación de la barra (`ui/sliding-thumb.tsx`), también Lista/Cuadrícula. _Requisitos: 11.18_
- [x] T083 Consumo: gasto arriba, saldo debajo en una línea (`untilDayShort`). Visto en el Honor. _Requisitos: 11.19_
- [x] T084 Oscuro como la demo: `DEMO_DARK` en `scripts/gen-tokens.mts` (solo la app). Comparado con la demo a 360 de ancho: el fondo mide lo mismo arriba, en medio y abajo. _Requisitos: 11.20_
- [x] T085 Aurora sin anillos ni líneas: `dither` y grano `FractalNoise` al 4 % en superposición, en coordenadas de la ventana y sobre el suelo pintado por Skia en cabecera, cuerpo y fundido (si no, sus bordes se ven); el lienzo cubre toda la pantalla y el fundido mezcla los mismos píxeles con una máscara. Medido en el Honor: degradado continuo y suelo #0D1412 exacto desde la mitad. _Requisitos: 11.21_
- [x] T086 Ajustes en Android: cabecera con `AuroraGround` y la pantalla envuelta en `AuroraScreen` (aurora y difuminado al desplazar). Visto en el Honor. _Requisitos: 11.22_
