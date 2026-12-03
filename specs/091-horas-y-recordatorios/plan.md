# Plan de implementación: Horas del negocio y recordatorios configurables

**Rama**: `091-horas-y-recordatorios` · **Fecha**: 2026-12-03 · **Spec**: [spec.md](spec.md) · **Investigación**: [research.md](research.md)

## Summary

La plataforma aprende a decir la hora como el país del negocio.

**El formato:**
- `COUNTRIES` gana `clock`: 12 h en los 23 países que lo usan según CLDR (América salvo Brasil, más Grecia y Chipre), 24 h en el resto.
- La ficha deja elegir «Según el país», «12 h» o «24 h» (`business_profiles.time_format`); el cambio recompila y avisa al worker, como un cambio de zona.
- Un solo formateador en `nexus_api` (`services/business/clock.py`) escribe «3:00 p. m.», «hoy a las…» y los rangos. Lo usan la API, el worker y el MCP.
- `@nexus/ui` tiene su espejo en TS, copiado a la app por generador. Los dos pasan los mismos vectores.

**Lo que recibe el agente:**
- La hora del turno, en el formato del negocio, más una frase de formato en `now_note`.
- El horario del prompt.
- Las herramientas: hora local y `*_said`, sin instantes UTC.

**El resto:**
- **Pantallas:** cortan los días en la zona del negocio.
- **Zona:** una sola escritura para la zona y el país, que recompila y avisa al worker.

**Los recordatorios de Servicios** pasan a dos avisos configurables:
- 12–72 h y 2–12 h, con la franja sin avisos que elige cada cliente (por defecto de 9:00 p. m. a 8:00 a. m.; inicio 18–23, final 5–11; no se apaga), el mínimo de 1 h y la petición a mano respetados;
- un aviso que no sale en sus 15 minutos ya no sale (5.14), y eso lo miran el cron y el remitente.
- Mismo cron y misma cola, con claves por aviso y por hora de la cita.
- El texto se sigue escribiendo al enviar, con «hoy» y «mañana».

**Para los negocios en 24 h no cambia ni un byte del prompt; en los avisos solo cambia «hoy» y «mañana» (4.2), que vale para todos.** Los clientes que ya existen conservan su aviso de 24 h. **Los negocios que ya existen en los 23 países pasan a 12 h al desplegar** (decisión de Luis): se listan antes y se avisa a sus partners (T078).

## Technical Context

- **Language/Version**: Python 3.11 (API, worker, MCP); TypeScript 5 (consola y panel con Next.js 16, `@nexus/ui`, app Expo).
- **Primary Dependencies**: FastAPI, SQLAlchemy 2 async, Alembic, Pydantic 2, Dramatiq/crons del worker, React 19. **Sin dependencias nuevas**.
- **Storage**: PostgreSQL. Una migración (siguiente número libre; hoy 0249):
  - columnas en `reservation_settings` (avisos y franja), `reservation_outbox` y `business_profiles` (`time_format`);
  - un tipo de evento nuevo.

  Ver [data-model.md](data-model.md).
- **Testing**:
  - pytest unit, integración e isolation;
  - vitest en `@nexus/ui` y la consola;
  - jest en la app;
  - vectores compartidos `clock-vectors.json`;
  - casos de evaluación del agente para leer horas (2.1, 2.3).
- **Target Platform**: la API, el worker de turnos, los crons de Reservas, la consola, el panel y la app (por tiendas).
- **Project Type**: plataforma web multi-tenant con app móvil.
- **Performance Goals**: el cron de avisos sigue en una pasada de 60 s por negocio. La ventana de candidatas crece de 24 h a `first_notice_hours` (como mucho 72 h), con el índice actual por `starts_at`.
- **Constraints**:
  - Negocios en 24 h, byte a byte igual: prompt, `now_note`, avisos y salidas de herramientas.
  - Los argumentos de las herramientas no cambian.
  - Las plantillas de Meta no cambian de cuerpo.
  - El despliegue no envía ningún mensaje.
  - El contrato de nombres de crons no cambia.
- **Scale/Scope**:
  - ~15 sitios del backend que escriben horas.
  - 5 modelos de salida de herramientas.
  - Unas 20 pantallas con horas de negocio.
  - Los negocios que hoy tienen país entre los 23 de CLDR: Jemma y los que liste `recompile_12h.py --dry-run` en prod (T078).

## Constitution Check

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento | ☑ | **Garantía 5, rozada:** el formato y la frase se escriben con el país y la zona **del** negocio, leídos del contexto. `test_091_clock_per_tenant.py` compila y monta el turno de un negocio en VE y otro en ES en el mismo proceso; ninguno lleva nada del otro, y `test_48` sigue en verde. **Garantía 1, rozada:** las columnas nuevas viven en tablas con RLS (`time_format` en `business_profiles`, la franja en `reservation_settings`); `test_43` las cubre sin tocarlo. **Garantía 6:** el log nuevo lleva `tenant_id`, sin teléfono ni texto. El `tenant_id` sale siempre del contexto; ninguna herramienta gana argumentos. |
| II | Superficie | ☑ | `0`: la API, el worker y los crons de hoy. No se abre ninguna. |
| III | Lo leído es dato | ☑ | Las instrucciones del partner se leen como texto para la revisión (D6) y nunca cambian el formato. Las salidas de herramientas siguen siendo datos. |
| IV | Acción consecuente | ☑ | Ninguna acción nueva del agente. Los avisos son automáticos y los configura el negocio con los permisos de hoy. La auditoría del cambio de ajustes guarda `updated_by`, como hoy, y el cambio de formato queda en la auditoría de la ficha. |
| V | Estados honestos | ☑ | Cada aviso que no sale dice por qué (5.10). Una pantalla sin zona dice que no la sabe (6.5), y la app deja de suponer «America/Santiago». En Aforo no aparecen los avisos: la ausencia se diseña. |
| VI | Por API | ☑ | Todo por la API de la consola; nada navega. |
| VII | Test primero | ☑ | Cada criterio EARS tiene su prueba en rojo antes del código (`tasks.md`, fase 2). Nada de `skip`. Las pruebas de hoy que fijan las 24 h se reescriben antes de tocar `automation.py`. |
| VIII | Licencias | ☑ | Sin dependencias nuevas. Se descartan `babel` e ICU por deriva, no por licencia. |
| IX | KB | ☑ | `[[research/2026-12-03-horas-y-recordatorios-autpro]]` tiene el porqué y las instrucciones para Autprod. La spec la cita. La 043 recibe su nota de enmienda en el mismo commit. |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 5, rozada: formato y frase por negocio. Garantía 1, rozada: columnas nuevas en tablas con RLS. Garantía 6: log nuevo con `tenant_id` y sin datos personales. | Tarea de `tests/isolation/test_091_clock_per_tenant.py` + `test_43` y `test_6` en la verificación |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | **Modelo:** una frase de formato en `now_note`, solo en negocios en 12 h (unos 40 tokens por turno), y `*_said` solo en 12 h. Con la lista de CLDR esto alcanza a todos los negocios de los 23 países, no solo a Jemma; el número sale de T078; los casos de evaluación nuevos se cobran como hoy, en la pasada de pruebas del agente. **Mensajes:** el segundo aviso es un saliente más, en el medidor de mensajes del cliente; fuera de la ventana sale por plantilla de Meta con su coste. Los clientes que ya existen lo tienen apagado. | Tarea de medición de tokens de `now_note` (12 h frente a 24 h) y tarea de comprobar que el saliente cuenta en el medidor |

## Project Structure

### Documentation (this feature)

```text
specs/091-horas-y-recordatorios/
├── spec.md · plan.md · research.md · data-model.md · quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── clock.md               # cómo se dice una hora; vectores mínimos
│   ├── tool-outputs.md        # salidas de herramientas sin UTC
│   ├── api-fields.md          # clock al lado de la zona
│   └── reservas-settings.md   # avisos: GET/PATCH, errores, historial, log
└── tasks.md
```

### Source Code

```text
apps/api/
├── alembic/versions/02NN_horas_y_avisos.py                 # columnas (avisos, franja, cola, time_format), CHECK, notice_skipped
├── scripts/recompile_12h.py                                  # paso de despliegue único (D13)
├── scripts/eval_091_hours.py                                  # los casos de horas contra el modelo real (2.1, CE-001)
├── src/nexus_api/services/business/
│   ├── profile.py            # Country.clock (23 países en 12 h), business_clock(country, chosen)
│   ├── clock.py              # nuevo: BusinessClock, time_said, range_said, day_said, when_said, parse_time_said
│   ├── hours.py              # phrase/shifts_text con BusinessClock
│   ├── compilation.py        # horario y fechas especiales con BusinessClock
│   └── profile_edits.py      # set_business_zone(), set_business_clock(); cambio de país o de formato recompila
├── src/nexus_api/services/agent_spec/compiler.py           # Facts.clock; incoherencia de formato (D6)
├── src/nexus_api/services/agent_console_policy.py          # zona del negocio, no UTC; BusinessClock
├── src/nexus_api/services/reservations/
│   ├── automation.py         # notice_plan, request_confirmations, claves, when_said, mark_skipped
│   ├── settings.py           # apply_defaults/apply_patch de los avisos
│   ├── templates.py          # _EXAMPLES con el formato del negocio
│   ├── core.py · views.py · calendar.py                     # textos con BusinessClock
├── src/nexus_api/db/models/reservation.py                  # columnas, EVENT_KINDS
├── src/nexus_api/db/models/business.py                     # BusinessProfile.time_format
├── src/nexus_api/services/{push_texts,email_catalog,client_invitation_email,business_hours,console_home,lite_home,partner_panel}.py
├── src/nexus_api/services/improvement/suggestions.py
├── src/nexus_api/services/testing/hour_cases.py            # nuevo: HOUR_CASES (2.1, 2.3), fijos en el repo
├── src/nexus_api/api/console/lite/{me,reservas,reservas_schemas,usage}.py
├── src/nexus_api/api/console/{tenants,business,schemas_business_sections,audit_words,schedules}.py
├── src/nexus_api/api/admin/tenants.py                      # usa set_business_zone; Tenant.clock
└── tests/
    ├── unit/test_091_clock.py · test_091_notice_plan.py · test_091_zone_single_writer.py · test_091_screen_days.py · test_091_hour_cases.py
    ├── unit/test_reservations_settings.py · test_reservations_templates_catalog.py   # reescritas
    ├── integration/reservas/test_worker_crons.py · test_worker_outbox.py · test_api_services.py · test_091_notices.py
    ├── integration/test_091_zone_change.py · test_091_recompile_12h.py · test_091_time_format.py
    └── isolation/test_091_clock_per_tenant.py
apps/worker/src/nexus_worker/
├── runtime/turn_clock.py · agent_loader.py · pipeline.py   # now_note con clock; bundle.clock; notas de herramientas
├── simulation/world.py · registry.py                        # mismo contrato que las herramientas
└── tests/unit/test_091_now_note.py
apps/mcp/src/nexus_mcp/servers/
├── reservas/{schemas,tools}.py · client/{schemas,tools}.py · notification/{schemas,tools}.py
├── booking/{schemas,tools}.py · commission/tools.py
└── ../../tests/test_091_no_utc_instants.py · test_091_tool_times.py
packages/ui/src/
├── lib/clock.ts · lib/clock-vectors.json · lib/format.ts (timeZone/clock)
└── components/time-field.tsx
apps/console/src/
├── components/inbox/* · components/reservas/{model/dates.ts,settings/services-settings.tsx,model/events.ts}
├── components/{schedules,builder,audit,metrics,playground,clients/v2}/…
├── components/business/sections/basics-section.tsx          # selector «Formato de hora» (1.5, 1.6)
├── app/(console)/{inbox/page.tsx,usage/usage-v2.tsx}
└── i18n/lanes/reservas.ts
apps/admin/src/
├── lib/format.ts · lib/tickets.ts
└── app/(dashboard)/tenants/[id]/… · components/conversation/message-bubble.tsx
apps/mobile/
├── scripts/gen-clock.mts · src/lib/clock.gen.ts
├── src/api/{reservas,endpoints}.ts · src/api/openapi.json · schema.gen.ts
├── src/features/{reservas/settings.tsx,reservas/waitlist.tsx,inbox/model.ts,inbox/thread/bubble.tsx}
└── src/i18n/{v13-reservas,reservas}.{es,en}.ts
specs/043-reservas/spec.md                                   # nota de enmienda (aclaración «¿Cuándo?», 2.5, 7.1)
docs/                                                        # el documento de Reservas y el del runtime, si describen el aviso o la hora del turno
```

**Structure Decision**:
- Cada cambio vive en el paquete que ya es dueño de lo que toca. No hay paquete nuevo.
- El formateador va en `nexus_api` porque la API, el worker y el MCP ya dependen de él, y en `@nexus/ui` porque la consola y el panel ya dependen de ese paquete.
- La app recibe una copia generada y comprobada, como hace hoy con los tokens.

## Orden de entrega

Las historias son independientes; este es el orden de valor:

1. **H1: formato, agente y herramientas.** Basta para CE-001. Lo pueden ver Autprod y Jemma sin tocar los avisos.
2. **H2: avisos** (backend, consola y app). Basta para CE-002, CE-003 y CE-006. Puede salir antes que H1, pero entonces el aviso diría «hoy a las 16:00» hasta que salga H1.
3. **H3: pantallas.**
4. **H4: una sola zona.**

**Puerta operativa:** antes del PR a `main`, `recompile_12h.py --dry-run` en prod lista los negocios que pasan a 12 h y Luis avisa a sus partners (T078). El despliegue de H1 incluye el paso `recompile_12h.py` en staging y luego en prod, con `--dry-run` primero. La app va por tiendas después del despliegue de la API. Hasta entonces, los avisos funcionan desde el servidor.

## Complexity Tracking

| Añadido que la spec no pedía | Por qué | Alternativa más simple, descartada |
|---|---|---|
| `notice`, `for_starts_at` y `send_at` en la cola | 5.9 exige que una reserva movida tenga avisos nuevos, y que el pendiente de la hora vieja no salga con el texto de la nueva. 5.6 y 5.14 exigen que el remitente sepa la hora del aviso para no mandarlo tarde ni dentro de la franja. | Claves sin hora: una reserva movida se quedaría sin aviso para siempre (lo de hoy). |
| Copia generada de `clock.ts` en la app | 1.4 prohíbe una segunda regla; la app no depende de `@nexus/ui`. | Escribirlo a mano en la app: dos implementaciones que derivan. |
| `TimeField` en `@nexus/ui` | 2.2 pide aceptar «3pm» en los campos de hora; los `<input type="time">` nativos no lo permiten y pintan en el formato del navegador. | Dejar los nativos: incumple 2.2 y 1.4. |
| Script de recompilación único | Los negocios en 12 h tienen que ver el horario nuevo sin esperar a que cambien su ficha. | Esperar a la siguiente edición de la ficha: Jemma seguiría con «de 10:00 a 19:00» semanas. |
| Lista de países copiada de CLDR en el código | 1.1 pide una sola tabla y que el formato no cambie solo. | Preguntar a ICU en marcha: cambia con la versión de Python, Node o Hermes (research D1, D2). |
| Franja sin avisos con dos columnas, sin interruptor | Luis pidió que la elija cada cliente y que no se apague; con los márgenes 18–23 y 5–11 siempre cruza la medianoche, así que la regla es una comparación. | Una franja fija de 21 a 8: no deja a cada cliente elegir. |
