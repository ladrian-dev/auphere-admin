# Quickstart: comprobar la 091

**Spec**: [spec.md](spec.md) · **Contratos**: [contracts/](contracts/)

Cada bloque dice qué se corre y qué se espera. Las pruebas son las de `tasks.md`; aquí solo se agrupan para verificar de punta a punta.

## Requisitos previos

```bash
docker compose up -d
```

```bash
cd apps/api && uv sync && uv run alembic upgrade head
```

Una suite de pytest a la vez sobre la misma base (memoria: dos ejecuciones dan rojos ajenos).

## 1. El formato (Historia 1)

```bash
cd apps/api && uv run pytest tests/unit/test_091_clock.py -q
```

```bash
pnpm --filter @nexus/ui test -- clock
```

**Qué se espera:**
- Los dos lados pasan los mismos vectores de `packages/ui/src/lib/clock-vectors.json`: «3:00 p. m.», «12:00 a. m.», «a la 1:15 p. m.», «3:00 PM», y «15:00» en 24 h.
- Un negocio en España da los mismos bytes que hoy en `now_note` y en `phrase`, y en `when_text` para una cita de otro día. Las de hoy y mañana pasan a «hoy a las 16:00» y «mañana a las…» también en 24 h (4.2).
- `business_clock` da 12 h exactamente en los 23 países de CLDR, y el formato elegido en la ficha manda sobre el del país.

```bash
cd apps/api && uv run pytest tests/integration/test_091_time_format.py -q
```

```bash
pnpm --filter console test -- basics-time-format
```

**Qué se espera:**
- Un negocio en ES con «12 h» elegido en la ficha recibe `clock: "12h"` y «3:00 p. m.» desde su siguiente turno; con «Según el país», vuelve a «15:00».
- El cambio recompila el horario del prompt sin versión nueva y publica `PROMOTE_CHANNEL`; el negocio de al lado no cambia.

## 2. Lo que recibe el agente (Historias 1 y 4)

```bash
cd apps/worker && uv run pytest tests/unit/test_091_now_note.py -q
```

```bash
cd apps/mcp && uv run pytest tests/test_091_no_utc_instants.py tests/test_091_tool_times.py -q
```

```bash
cd apps/api && uv run pytest tests/isolation/test_091_clock_per_tenant.py tests/isolation/test_5_prompt_render_is_isolated.py tests/isolation/test_48_compilation_is_deterministic.py -q
```

**Qué se espera:**
- `now_note` de Caracas lleva «3:00 p. m.» y la frase de formato; la de Madrid no cambia.
- Ninguna salida de herramienta lleva un instante UTC.
- `schedule_reminder` con «2026-12-04T10:00» se guarda como 14:00 UTC para Caracas.
- El prompt de A no lleva el formato ni la zona de B.

## 3. Los recordatorios (Historia 2)

```bash
cd apps/api && uv run pytest tests/unit/test_091_notice_plan.py tests/integration/reservas/test_worker_crons.py tests/integration/reservas/test_worker_outbox.py tests/integration/reservas/test_091_notices.py -q
```

**Qué se espera, con reloj fijo** (los escenarios de la Historia 2 y los casos límite; franja por defecto de 21:00 a 8:00 salvo donde se dice):

| Reserva | Primer aviso (24 h) | Segundo aviso (6 h) |
|---|---|---|
| hecha 3 días antes, cita a las 16:00 | sale 24 h antes | sale a las 10:00 |
| hecha a las 21:00 del día anterior | `booked_after` | sale a las 10:00: «hoy a las 4:00 p. m.» |
| hecha 3 h antes | `booked_after` | `booked_after` |
| cita a las 11:00 | — | movido a las 8:00 (final de la franja); sale |
| cita a las 9:00, franja del negocio de 22:00 a 7:00 | — | caía a las 3:00; movido a las 7:00; sale |
| cita a las 8:30 | — | `night` |
| petición a mano a las 10:58 | — | `asked_by_hand` (aviso de las 11:00) |
| fila `ask:{id}:auto` anterior al despliegue | cuenta como hecho; no sale nada | según ajuste |
| reserva movida | claves nuevas; el pendiente de la hora vieja pasa a `stale`; el aviso cuya hora ya pasó al moverla, `booked_after` | ídem |
| segundo aviso encendido a las 14:00; cita a las 18:00 (su hora era las 12:00) | — | `late`: no sale de golpe |
| primer aviso subido de 24 a 72 h | `late` para las citas cuya hora de 72 h ya pasó | — |
| cron parado de 20:50 a 21:30; aviso de las 20:55 | `late`, nunca dentro de la franja | — |
| fila `pending` de las 20:58 que el remitente toma a las 21:01 | `late`, sin mensaje | — |

- Una pasada de `request_confirmations` sobre una base con filas anteriores al despliegue y ajustes migrados no encola **ningún** `pending` (5.12).
- La suite del worker sigue verde, sin cron nuevo:

```bash
./scripts/verify.sh py
```

## 4. Los ajustes (Historia 2)

```bash
cd apps/api && uv run pytest tests/integration/reservas/test_api_services.py -q
```

```bash
pnpm --filter console test -- reservas/settings
```

```bash
./scripts/verify.sh mobile
```

**Qué se espera:**
- PATCH con `second.hours = 30` → 422 `notices.second.hours`; con `quiet.from = 17` → 422 `notices.quiet.from`; con `quiet.until = 12` → 422 `notices.quiet.until`.
- `GET` trae `notices.quiet` con 21 y 8 en un cliente que ya existía.
- En Aforo, `notices` no aparece.
- La consola y la app pintan los dos avisos con sus horas y la franja («de 9:00 p. m. a 8:00 a. m.» en 12 h), y ya no dicen «24 horas antes».

## 5. Las pantallas (Historia 3)

```bash
cd apps/api && uv run pytest tests/unit/test_091_screen_days.py -q
```

```bash
TZ=Europe/Madrid pnpm --filter console test -- 091
```

**Qué se espera:**
- Con el reloj a las 01:30 UTC del día siguiente (21:30 de Caracas), Inicio, Consumo y el Inicio del partner cuentan en el día de Caracas.
- La Bandeja pinta «9:15 p. m.» con «Hora de Caracas».
- Un render en servidor con `TZ=UTC` da el mismo HTML que en el navegador.

## 6. Una sola zona (Historia 4)

```bash
cd apps/api && uv run pytest tests/unit/test_091_zone_single_writer.py tests/integration/test_091_zone_change.py -q
```

**Qué se espera:**
- Un cambio de zona desde el panel deja igual el negocio, la ficha y el prompt activo, y publica `PROMOTE_CHANNEL`.
- Una asignación nueva a `.timezone` fuera de `set_business_zone` pone el barrido en rojo.

## 7. Antes de fusionar

```bash
./scripts/verify.sh lint
```

```bash
./scripts/verify.sh js
```

```bash
./scripts/verify.sh mobile
```

Y en staging:
- recompilar los negocios en 12 h (`scripts/recompile_12h.py --dry-run` y luego sin él);
- en un negocio de prueba en ES, elegir «12 h» en la ficha y ver «3:00 p. m.» en el siguiente turno;
- mover la franja a 22:00–7:00 en la consola y volver a la de por defecto;
- una reserva de prueba hecha «la noche anterior» en un negocio de prueba con país VE, que reciba el segundo aviso con «hoy a las …».

Y antes del PR a `main`: `recompile_12h.py --dry-run` en prod y la lista de negocios por partner (T078).
