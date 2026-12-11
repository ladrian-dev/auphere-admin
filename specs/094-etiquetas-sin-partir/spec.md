# Especificación: una etiqueta nunca se parte letra a letra junto a un valor largo

**Rama**: `hotfix/094-etiquetas-sin-partir` · **Creada**: 2026-12-04 · **Estado**: Hotfix, spec retroactiva (excepción §2 de `docs/spec-driven-development.md`)

**Entrada**: captura del owner en iPhone con la app ya publicada (2026-12-04). En Ajustes, la fila «Negocio» con el negocio «Demo de Mantenimiento y Reparación» muestra la etiqueta en vertical, una letra por línea. Andrés: «puedes corregir de que eso no suceda en ninguna parte de la app».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | Ninguna: solo maquetación de la app móvil. |
| **Garantías de aislamiento tocadas** | **Ninguna de las 7.** |
| **Nota de KB que la justifica** | Ninguna: hotfix. |
| **Qué se mide** | **Nada.** |

## Por qué

`Line` de `app/ajustes.tsx` daba a la etiqueta `flex: 1` (base cero) y al valor `flexShrink: 1` sin tope. Con un valor largo, el valor se quedaba casi todo el ancho y la etiqueta encogía hasta partir la palabra. `Row` de `ui/group.tsx` tenía el mismo defecto al revés: el valor con `flexShrink: 0` nunca cedía. Lo usan la hoja de una reserva («Cuándo», «Con» con el nombre del profesional, «Teléfono») y los ajustes de Reservas (horarios con dos turnos).

## Requisitos

1.1 WHEN una fila muestra una etiqueta y un valor en la misma línea THEN la etiqueta DEBE conservar su ancho natural y sus palabras enteras, y el valor DEBE partirse en líneas dentro de su parte, alineado a la derecha, sin cortarse.

1.2 El valor DEBE ocupar como máximo el 55 % de la fila. Así una etiqueta larga conserva al menos el 45 % y solo se partiría una palabra más ancha que eso.

1.3 Con texto grande (R4.7 de la spec 042) la etiqueta y el valor se siguen apilando, y el valor apilado ocupa todo el ancho y empieza a la izquierda.

La regla vive en un solo sitio, `ui/label-value.ts`, y la usan `Line` y `Row`. Se revisó el resto de la app: las demás filas con un dato al lado (nombre del contacto y hora, filtros, etiqueta de estado y vista previa, consumo por agente) ya recortan con «…» o se envuelven y no parten palabras.

## Fuera

- La etiqueta de estado de una conversación con el nombre de quien la atiende (`conversation-row.tsx`, tope de 140): un nombre muy largo se corta sin «…». No parte palabras; va aparte.
