# Plan: Android como la demo, primer lote

**Rama**: `087-android-como-la-demo` · **Spec**: [spec.md](spec.md) · **Fecha**: 2026-11-30

## Resumen

Cuatro cambios en `apps/mobile`, sin API ni dependencias nuevas:

1. **Barra de pestañas** (R1): `NativeTabs` recibe en Android los colores de la marca y `labelVisibilityMode="labeled"`. Los valores salen de una función pura de `lib/modules.ts`, que es lo que se prueba.
2. **Reservas** (R2): en Android, «Nueva reserva» pasa del botón flotante extendido a la cabecera, como un `IconButton` delante del ⋯ y de Ajustes. El flotante pequeño de llegada sin reserva se queda.
3. **Entrar** (R3): el titular nuevo en `v13-entrar.{es,en}.ts`; una banda del color de la marca detrás de la barra de estado que aparece cuando el contenido se ha desplazado; y una cabecera más baja en teléfonos de 800 dp.
4. **Cambio de tema** (R4): prueba técnica en el Honor (T020–T023) antes de elegir el arreglo.

## Contexto técnico

- Expo SDK 58, React Native 0.88, expo-router 58 (`NativeTabs` de `expo-router/native-tabs`).
- `NativeTabs` acepta en Android `backgroundColor`, `indicatorColor`, `iconColor` (`default` y `selected`), `tintColor`, `badgeBackgroundColor` y `labelVisibilityMode` (tipos en `node_modules/expo-router/build/native-tabs/types.d.ts`). Ningún color escrito a mano: todo de `useTheme().colors`.
- Colores elegidos (`tokens.gen.ts`): fondo `card` (#FFFFFF / #18201D), indicador `highlightSoft` (menta al 16 %), activo `primaryText` (#03624C / #2CC295), inactivo `mutedForeground`, insignia `danger`.
- Entrar ya usa `KeyboardAwareScrollView`; la banda se activa con `onScroll` (desplazamiento mayor que 0) y usa `brandGround` (#032221), el mismo suelo del líquido.
- Altura de la cabecera de Entrar: hoy `clamp(300, 45 % del alto, 420)`. Pasa a `clamp(260, 38 % del alto, 380)`; en el Honor (804 dp) queda en 305 dp, suficiente para el logo y un titular de dos líneas.

### Requisito 4: causa y opciones

Medido en el Honor el 2026-11-30: en oscuro, MagicOS dibuja la letra un poco más fina y estrecha (2–3 px menos en «Sin leer 3»). Si la app arranca en oscuro, React Native mide los textos con esa letra; al pasar a claro, la letra se ensancha y la última palabra salta a una línea que no se ve. Al revés no ocurre, porque la letra se estrecha.

El cambio de color vuelve a pintar los textos, pero la medida sigue saliendo estrecha, así que el contexto que mide no recibe la configuración nueva. Opciones a probar, por este orden:

| Opción | Qué hace | Coste |
|---|---|---|
| A | Al cambiar el esquema, actualizar la configuración del contexto de la aplicación desde `MainActivity.onConfigurationChanged` (plugin de configuración de Expo) y volver a pintar | Código nativo pequeño, sin perder la pantalla |
| B | Quitar `uiMode` de `android:configChanges` para que Android recree la actividad | Sin código, pero la app vuelve a montar la raíz: se pierde la pantalla y lo escrito, y la spec (R4.2) lo prohíbe salvo que el owner acepte |
| C | Volver a montar el árbol de pantallas con una clave del esquema | Igual que B |

Se prueba A en el Honor. Si A no basta, se vuelve al owner con B y C medidas antes de seguir.

## Constitution Check

| Principio | Cumplimiento |
|---|---|
| I. Aislamiento | No se toca la API ni datos de clientes. |
| II. Superficie de confianza | Ninguna nueva. |
| III. Lo leído es dato | Sin cambios. |
| IV. Acción consecuente | Sin cambios. |
| V. La pantalla no miente | La barra y Reservas siguen diciendo lo mismo, con los colores y el sitio de la demo; el botón que desaparece sin conexión sigue desapareciendo. |
| VI. Por API | Sin cambios. |
| VII. Test primero | T001–T006 se escriben en rojo antes del código. |
| VIII. Licencias | Ninguna dependencia nueva. |
| IX. KB y repo | El porqué está en la auditoría (fuera del repo) y en `evidence/`. |

## Estructura

```text
apps/mobile/
├── src/lib/modules.ts                  tabBarAndroid(colors): colores y etiquetas de la barra
├── src/app/(app)/_layout.tsx           NativeTabs con esos valores
├── src/features/reservas/screen.tsx    «Nueva reserva» en la cabecera de Android
├── src/app/sign-in.tsx                 banda de la barra de estado y cabecera más baja
├── src/i18n/v13-entrar.{es,en}.ts      titular
└── __tests__/                          tabs, reservas-dia, sign-in
```
