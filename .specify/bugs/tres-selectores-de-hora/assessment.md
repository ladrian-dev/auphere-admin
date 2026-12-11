# Bug Assessment: tres formas distintas de elegir una hora

- **Slug**: tres-selectores-de-hora
- **Created**: 2026-12-07
- **Source**: ticket AU-4 del panel (2026-12-04), «Selector de horas más cómodo». Decisión de Luis el 2026-12-07: aceptar 12 h y 24 h, pero con una sola forma de elegir la hora, según el sistema de diseño de Auphere y las guías de Apple.
- **Verdict**: valid
- **Severity**: low

## Symptom

La misma tarea, elegir una hora del día, tiene tres controles distintos:

| Control | Dónde | Cómo se elige |
|---|---|---|
| `TimeField` (spec 091) | consola de partners: horario del negocio, alta de cliente, horario del agente, rutinas | Solo se escribe («3pm», «15:00»). No hay lista. |
| `NativeSelect` con `timeChoices` | consola del cliente: horario del equipo (cada 30 min) y turnos de Aforo (cada 15 min) | Solo se elige de la lista. No se puede escribir. |
| `<input type="time">` | panel, alta de cliente | Va con el reloj del navegador, no con el del negocio, y no admite «24:00». |

Quien pasa de una consola a otra aprende tres veces lo mismo. Y en cada una le falta la mitad: escribir rápido o ver las horas posibles.

## Suspected Code Paths

- `packages/ui/src/components/time-field.tsx`
- `apps/console/src/components/reservas/settings/hours-editor.tsx` (`TimeSelect`)
- `apps/console/src/components/reservas/settings/capacity-settings.tsx` (`TimeSelect`)
- `apps/console/src/components/reservas/model/hours.ts` (`timeOptions`, `timeChoices`)
- `apps/admin/src/components/forms/business-hours-picker.tsx`

## Root Cause Hypothesis

La 091 cambió los `<input type="time">` de la consola de partners por el `TimeField`, pero dejó los desplegables del lite con etiquetas nuevas, y el panel no entraba en su alcance. Nadie unificó el concepto (ver «un flujo por concepto»).

## Proposed Remediation

Un solo control en `@nexus/ui`, el `TimeField`, que sea a la vez campo y lista. Es lo que hacen el selector de hora compacto de Apple y el de Google Calendar.

- Escribir sigue igual, con el mismo lector, 12 h y 24 h, y la pregunta «¿mañana o tarde?».
- Al hacer clic, con el galón o con ↓, se abre la lista de horas cada `step` minutos, en el formato del negocio, con la actual centrada y marcada.
- Al escribir, la lista se queda con la hora que se escribe.
- `step` es obligatorio, para que cada sitio diga el suyo.
- Se construye sobre Base UI Autocomplete, porque admite texto libre. El `Combobox` del paquete obliga a elegir de la lista, y aquí se necesita poder escribir.
- Sustituye a los desplegables del lite y al `<input type="time">` del panel.
- Se quitan `timeOptions` y `timeChoices`, que se quedan sin uso.
