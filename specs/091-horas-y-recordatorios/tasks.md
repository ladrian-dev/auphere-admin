---

description: "Tareas de la spec 091: horas del negocio y recordatorios configurables"
---

# Tasks: Horas del negocio y recordatorios configurables

**Input**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Reglas**:
- Cada tarea cita sus requisitos.
- Test primero (§VII): cada fase escribe sus pruebas, las ve en rojo y después implementa. Las pruebas que hoy fijan las 24 h (`test_worker_crons.py`, `test_worker_outbox.py`, `test_reservations_settings.py`, `test_reservations_templates_catalog.py`) se reescriben **antes** de tocar `automation.py`.
- Aislamiento: T009–T010.
- Sin dependencias nuevas.
- Sin commits: los hace Luis con el guion de T074.
- Una suite de pytest a la vez sobre la misma base.
- Ningún teléfono, texto ni wamid de prod en fixtures ni en evidencias.

**Tareas añadidas tras la revisión de Luis (2026-12-03, tarde)**: T075–T077 (formato elegido en la ficha, US1) y T078 (aviso a los partners de los países en 12 h, Fase 7). Van en su fase y no se renumera nada, para no romper las referencias.

**Orden de historias**: US1 → US2 → US3 → US4. US1 y US2 son P1 e independientes entre sí una vez terminada la Fase 2. Si US2 sale antes, sus avisos dicen «hoy a las 16:00» hasta que salga US1.

## Fase 1: Base

- [X] T001 Comprobar el número de la migración: `uv run alembic heads` en `apps/api` y `ls .claude/worktrees/*/apps/api/alembic/versions/` del repo principal. El 2026-12-03 la 0248 es de la 088 (`0248_client_partner_move.py`), así que esta toma la 0249. Si alguien la tomó al fusionar, se usa la siguiente y se cambia en `data-model.md` y `plan.md`. _Requisitos: —_
- [X] T002 [P] Crear `packages/ui/src/lib/clock-vectors.json` con **todos** los casos de [contracts/clock.md](contracts/clock.md) (`time_said`, `range_said`, `when_said` con `now` fijo y zona, `parse_time_said`). Una lista de objetos `{fn, clock, language, zone?, args, now?, out}`. Es la única fuente de casos para pytest, vitest y jest. _Requisitos: 1.2, 1.3, 2.2, 4.2_

## Fase 2: Fundacional (el formateador)

**⚠️ Bloquea a todas las historias.**

- [X] T003 [P] Pruebas en rojo en `apps/api/tests/unit/test_091_clock.py`:
  - recorren `clock-vectors.json` (ruta relativa a la raíz del repo) contra `nexus_api.services.business.clock`;
  - `business_clock("VE") == "12h"`, `business_clock("AR") == "12h"`, `business_clock("GR") == "12h"`, `business_clock("ES") == "24h"`, `business_clock("BR") == "24h"`, `business_clock(None) == "24h"`, `business_clock("XX") == "24h"`;
  - el formato elegido manda: `business_clock("VE", chosen="24h") == "24h"`, `business_clock("ES", chosen="12h") == "12h"`, `business_clock(None, chosen="12h") == "12h"`;
  - el conjunto exacto: `{c for c, v in COUNTRIES.items() if v.clock == "12h"}` es `US, CA, MX, GT, SV, HN, NI, CR, PA, CU, DO, PR, CO, VE, EC, PE, BO, CL, AR, UY, PY, GR, CY`. Un país de más o de menos pone la prueba en rojo;
  - `load_clock(session)` lee el negocio del contexto y no acepta un `tenant_id`: su firma no tiene ese parámetro;
  - con una zona inválida cae en UTC y deja el log `business.clock.unknown_timezone` con `tenant_id`;
  - en 24 h, `time_said(15, 0)` da `"15:00"` byte a byte, y ninguna salida lleva U+00A0 ni U+202F.

  _Requisitos: 1.1, 1.2, 1.3, 1.6_
- [X] T004 [P] Pruebas en rojo en `packages/ui/src/lib/__tests__/clock.test.ts`: los mismos vectores contra `timeSaid`, `rangeSaid`, `whenSaid` y `parseTimeSaid`. `wallTime(at, "America/Caracas")` da horas y minutos locales con `TZ=UTC` y con `TZ=Europe/Madrid`. _Requisitos: 1.2, 1.3, 2.2_
- [X] T005 Implementar en `apps/api/src/nexus_api/services/business/profile.py`:
  - `Country.clock: Literal["12h", "24h"] = "24h"`;
  - el parámetro `clock` en `_c(...)`;
  - `clock="12h"` en las líneas de los 23 países de CLDR (research D1): `US, CA, MX, GT, SV, HN, NI, CR, PA, CU, DO, PR, CO, VE, EC, PE, BO, CL, AR, UY, PY, GR, CY`. Ya están todos en `COUNTRIES`; solo cambia su línea;
  - `business_clock(country, chosen=None) -> Literal["12h", "24h"]` junto a `business_language`, exportado en `__all__`: `chosen` si viene; si no, la línea del país; si no hay país o no está, «24h».

  _Requisitos: 1.1, 1.6_
- [X] T006 Implementar `apps/api/src/nexus_api/services/business/clock.py` según [contracts/clock.md](contracts/clock.md):
  - `BusinessClock` (frozen: `zone_name`, `zone`, `clock`, `language`);
  - `async load_clock(session)`, que lee `tenants.timezone`, `business_profiles.country` y `business_profiles.time_format` del negocio del contexto (la columna es de T076: hasta entonces, `chosen=None`) (`require_current_tenant()`), sin parámetro `tenant_id`. Los crons ya fijan el contexto de cada negocio en `process_tenant`;
  - `time_said`, `range_said` (24:00 → «12:00 a. m.» en 12 h; «24:00» en 24 h, como hoy), `day_said`, `when_said` («a la» solo con la 1 en 12 h) y `parse_time_said`.

  Espacios U+0020. T003 en verde. _Requisitos: 1.2, 1.3, 1.6, 4.2_
- [X] T007 Implementar `packages/ui/src/lib/clock.ts` (espejo escrito a mano de T006; `wallTime` con `Intl.DateTimeFormat#formatToParts` y `hourCycle: "h23"`, que solo da números) y exportarlo en el índice de `@nexus/ui`. T004 en verde. _Requisitos: 1.2, 1.4, 2.2_
- [X] T008 La app:
  1. `apps/mobile/scripts/gen-clock.mts` copia `packages/ui/src/lib/clock.ts` a `apps/mobile/src/lib/clock.gen.ts` con el `BANNER` de `_write.mts`.
  2. Se añade a `gen` y a `gen:check` en `apps/mobile/package.json`.
  3. `apps/mobile/src/lib/__tests__/clock.test.ts` recorre los mismos vectores.

  Cierra con `./scripts/verify.sh mobile` en verde. _Requisitos: 1.4_

**Checkpoint**: el formateador existe en Python, en `@nexus/ui` y en la app, y los tres pasan los mismos vectores.

---

## Fase 2b: Las puertas de la constitución

- [X] T009 [P] Garantía 5 (rozada) en `apps/api/tests/isolation/test_091_clock_per_tenant.py`. Dos negocios en el mismo proceso: A en VE («America/Caracas») y B en ES («Europe/Madrid»). Además, un tercer caso: B con «12 h» elegido en la ficha (`time_format`) no cambia el formato de A ni de otro negocio en ES sin elección, en `load_clock`, en el `AgentBundle` y en el prompt compilado.
  - El prompt compilado de A lleva el horario en 12 h y el de B en 24 h. Ninguno lleva la zona, el formato ni el horario del otro, aunque se compilen intercalados.
  - `now_note` con el `AgentBundle` de cada uno solo lleva lo suyo.
  - `reservas.find_slots` en el contexto de A da `said` y en el de B no.
  - El `BusinessClock` se resuelve del contexto: ninguna función pública acepta un `tenant_id` del llamante fuera de los crons.

  En rojo bloquea el merge. _Requisitos: 1.1, 3.1, 3.3_
- [X] T010 [P] Garantías 1 y 6 (rozadas):
  - `apps/api/tests/isolation/test_43_force_and_composite_fk_sweep.py` y `test_21_rls_covers_every_tenant_table.py` corren sin cambios con la migración aplicada. Si hay que tocar su inventario, es un error del diseño.
  - En `apps/api/tests/isolation/test_6_logs_carry_tenant_id.py`, un caso nuevo: una pasada de `request_confirmations` que salta un aviso emite `reservas.notice.skipped` con `tenant_id` y sin `contact_phone`, nombre ni texto. Si el archivo ya barre todos los eventos de un módulo, basta con que el barrido incluya `reservations/automation.py`; se dice cuál de las dos cosas se hizo en la línea de entrega.

  _Requisitos: 5.10_
- **Licencias**: no aplica. El plan no instala ninguna dependencia; `babel` e ICU se descartan en research D2.
- [X] T011 Medidor:
  1. Medir con el tokenizador del modelo por defecto los tokens de `now_note` en 12 h frente a 24 h, y los de una salida de `find_slots` con y sin `said`. Dejar las cifras en `specs/091-horas-y-recordatorios/evidence/medidor.md`.
  2. Una prueba de integración en `apps/api/tests/integration/reservas/test_091_notices.py` comprueba que el segundo aviso enviado crea su `Message` saliente igual que el primero, y por tanto entra en el medidor de mensajes del cliente que ya ve el partner en Consumo.
  3. Decir en `evidence/medidor.md` en qué pantalla lo ve: Consumo del cliente, mensajes salientes.

  _Requisitos: 5.3_

**Checkpoint**: las puertas tienen dueño.

---

## Fase 3: User Story 1 — Las horas se dicen como en el país del negocio (P1) 🎯 MVP

**Goal**: el agente, las herramientas, los avisos, los push y las pantallas que ya usan la zona del negocio dicen «3:00 p. m.» en un negocio de un país en 12 h (VE en las pruebas) y «15:00», como hoy, en el resto. La ficha deja elegir «Según el país», «12 h» o «24 h».

**Independent Test**: con un negocio en VE y otro en ES, la misma reserva se dice «3:00 p. m.» y «15:00» en la hora del turno, el horario del prompt, las salidas de herramientas, los avisos y el push. Los negocios en 24 h dan los mismos bytes que antes. Un negocio en ES con «12 h» elegido en la ficha dice «3:00 p. m.» desde su siguiente turno.

### Tests (en rojo primero)

- [X] T012 [P] [US1] `apps/worker/tests/unit/test_091_now_note.py`:
  - `now_note("America/Caracas", clock="12h", now=…)` lleva «3:00 p. m.» y la frase de formato de research D4;
  - `now_note("Europe/Madrid", clock="24h", now=…)` es **byte a byte** la cadena de hoy (golden copiado de `develop` d947da25 antes de tocar nada);
  - `turn_environment` (compañero de consola) no cambia;
  - el cargador del `AgentBundle` (`agent_loader.py`) da `clock == "12h"` para un negocio en ES con `time_format = '12h'` y `"24h"` para uno en VE con `'24h'`: el formato elegido llega al agente, no solo el del país.

  _Requisitos: 1.3, 1.6, 2.3, 3.1, 3.2_
- [X] T013 [P] [US1] `apps/api/tests/unit/test_091_business_hours_text.py`:
  - `hours.phrase`, `shifts_text` y la línea de fechas especiales de `compilation.py` en 12 h («Abrimos de lunes a viernes de 9:00 a. m. a 5:30 p. m.») y en 24 h (idéntica a hoy);
  - el cierre a las 24:00;
  - `business_hours.business_hours_label` igual que la frase.

  _Requisitos: 1.2, 1.3, 3.1_
- [X] T014 [P] [US1] `apps/mcp/tests/test_091_no_utc_instants.py`, el barrido de [contracts/tool-outputs.md](contracts/tool-outputs.md): todo `output_model` del registro MCP, con sus anidados. Ningún `datetime` fuera del inventario cerrado de 5 entradas (techo 5), y cada una se serializa con `-04:00` en un negocio de Caracas. _Requisitos: 3.3_
- [X] T015 [P] [US1] `apps/mcp/tests/test_091_tool_times.py`:
  - `BookingBrief` sin `starts_at`, con `start_said`/`end_said` en 12 h y sin ellos en 24 h;
  - `find_slots` con `said` y `first_fit_said`;
  - `client.get_history` con `date`, `start` y `start_said`, sin `starts_at`;
  - `notification.schedule_reminder` con `run_at="2026-12-04T10:00"` (sin desfase) guarda `14:00Z` para Caracas, y respeta uno con desfase;
  - `booking.*` corta `from_date`/`to_date` en la zona del negocio;
  - `commission.*` corta el día en la zona;
  - los argumentos de entrada no cambian: los esquemas de entrada son iguales a los de hoy.

  _Requisitos: 3.3, 3.4, 3.5_
- [X] T016 [P] [US1] `apps/worker/tests/unit/test_091_simulation_contract.py`: lo que `simulation/registry.py` devuelve al modelo para `reservas.*` y `find_slots` tiene las mismas claves que el servidor real en 12 h y en 24 h. Se compara con el esquema de salida del MCP, no con una copia. _Requisitos: 3.3_
- [X] T017 [P] [US1] `apps/worker/tests/unit/test_091_tool_notes.py`: la nota de herramientas ya usadas (`pipeline.py`, hoy línea ~3058) escribe la hora en la zona y el formato del negocio, sin «UTC». _Requisitos: 3.3_
- [X] T018 [P] [US1] `apps/api/tests/unit/test_091_format_incoherence.py`:
  - con `Facts.clock="12h"`, el texto «Límites: … Utiliza el formato de 24 horas.» da una `Incoherence("contradicts_business", …)` que cita la frase y «3:00 p. m.»;
  - «formato de 12 horas» no la da;
  - en 24 h, «usa a. m. y p. m.» la da;
  - un «16:00» suelto sin instrucción de formato no la da (eso es de `_hours_said`).

  _Requisitos: 3.6_
- [X] T019 [P] [US1] `apps/api/tests/unit/test_091_business_texts.py`. Cada texto, en 12 h (VE) y en 24 h (ES, igual que hoy):
  - `automation.when_text` → `when_said` y `compose()`;
  - `templates._EXAMPLES["cuando"]`: en VE, «el jueves 23 a las 8:30 p. m.»; en ES, «el jueves 23 a las 20:30»;
  - `push_texts`;
  - `email_catalog.format_day_*` con hora;
  - `audit_words`;
  - los textos de `reservations/views.py`, `core.py:858` y `calendar.py:61`;
  - las cadenas de `api/console/lite/reservas.py`.

  _Requisitos: 1.4, 4.1, 4.3, 4.4_
- [X] T020 [P] [US1] `apps/api/tests/integration/test_091_clock_fields.py`, contrato de [contracts/api-fields.md](contracts/api-fields.md):
  - `clock` en `LiteBusinessOut`, `SettingsOut`, `ClientDetailV2`, filas de cliente, `Basics` (con `clock_example`), `SchedulePage`, la sesión del Playground, el informe y el `Tenant` del panel;
  - el tipo de `timezone` no cambia en ninguna respuesta (la app 1.3.1 lo consume);
  - un negocio en VE **sin** el módulo Reservas recibe `clock: "12h"` en `LiteBusinessOut` y en su ficha, y `GET /console/lite/reservas/settings` le sigue respondiendo como hoy a quien no tiene el módulo (caso límite «Sin Reservas»).

  _Requisitos: 1.4, 1.5, 6.5_

### Implementation

- [X] T021 [US1] Worker:
  - `runtime/turn_clock.py`: `now_note(timezone_name, *, clock="24h", now=None, owner=…)`. En 24 h, la cadena de hoy; en 12 h, la hora con `time_said` y la frase de research D4.
  - `runtime/agent_loader.py`: `AgentBundle.clock`, cargado junto a `timezone` (282–288) con el formato **efectivo**, `business_clock(country, chosen=time_format)` (lee también `business_profiles.time_format`; hasta T076, `chosen=None`).
  - `pipeline.py`: pasa `bundle.clock`.

  T012 en verde. _Requisitos: 2.3, 3.1, 3.2_
- [X] T022 [US1] `services/business/hours.py` (`phrase`, `shifts_text`, `_WORDS` con `BusinessClock`; `_fmt` sigue solo para guardar) y `services/business/compilation.py` (122, 209, 238: horario y fechas especiales). `services/business_hours.py` (`business_hours_label`) también. T013 en verde, y `test_48_compilation_is_deterministic.py` sin cambios en sus fixtures. _Requisitos: 1.2, 1.3, 3.1_
- [X] T023 [US1] MCP, según [contracts/tool-outputs.md](contracts/tool-outputs.md):
  - `servers/reservas/{schemas,tools}.py`: `BookingBrief` sin `starts_at`, con `start_said`/`end_said`; `SlotOut.said`, `first_fit_said`. `*_said` se omite cuando es igual al HH:MM, con el `_drop_none` que ya existe.
  - `servers/client/{schemas,tools}.py`.
  - `servers/notification/{schemas,tools}.py`: `run_at` sin desfase en la zona del negocio, y la descripción del campo «Local time of the business (its timezone) unless an offset is given».
  - `servers/booking/{schemas,tools}.py` y `servers/commission/tools.py`.

  T014 y T015 en verde. _Requisitos: 3.3, 3.4, 3.5_
- [X] T024 [US1] `apps/worker/src/nexus_worker/simulation/{world,registry}.py`: guarda su UTC por dentro y devuelve al modelo el contrato de T023. T016 en verde. _Requisitos: 3.3_
- [X] T025 [US1] `apps/worker/src/nexus_worker/runtime/pipeline.py`: la nota de herramientas con `BusinessClock` del bundle. T017 en verde. _Requisitos: 3.3_
- [X] T026 [US1] `services/agent_spec/compiler.py`: `Facts.clock`, el efectivo (país y `time_format`), y su carga donde se arma `Facts` y la regla de formato en `incoherences()` (research D6), con el mismo `kind` `contradicts_business`. La revisión del constructor de la consola ya pinta ese tipo. Si su modelo trunca o reescribe el texto de la incoherencia, una prueba de vitest en `apps/console/src/components/builder/__tests__/` fija que sale entero. Si lo pinta tal cual, se anota en la línea de entrega. T018 en verde. _Requisitos: 3.6_
- [X] T027 [US1] Textos del backend con `BusinessClock`:
  - `reservations/automation.py`: `when_text` → `clock.when_said(starts_at, now=ahora)` **dentro de `compose()`**, al enviar;
  - `reservations/templates.py`: `_EXAMPLES` por negocio, `_spec(clock)`;
  - `reservations/views.py`, `core.py`, `calendar.py`: al implementar se vio que lo que escriben (`local.start`/`local.end`, el `moved` del historial y `clash.local`) son datos que la agenda de la consola y la app 1.3.1 leen como números, no texto. Siguen en `HH:MM` (D3) y una prueba lo fija;
  - `push_texts.py` (y su llamante, `push_fanout.py`), `email_catalog.py` (sin horas que cambiar: sus `format_day_*` no escriben hora), `api/console/audit_words.py` (y `api/console/audit.py`, de un solo negocio; el panel que mezcla negocios queda como hoy) y `api/console/lite/reservas.py`.

  T019 en verde. Reescribir el helper `when()` de `tests/integration/reservas/_worker.py` para que use `when_said`. _Requisitos: 1.4, 4.1, 4.3, 4.4_
- [X] T028 [US1] `clock` en la API según [contracts/api-fields.md](contracts/api-fields.md), siempre el efectivo (`business_clock(country, chosen=time_format)`; hasta T076, `chosen=None`):
  - `api/console/lite/me.py` (el tipo de `timezone` no cambia) y `api/console/lite/reservas_schemas.py`;
  - `api/console/tenants.py`, `api/console/business.py` (`clock_example`) y `api/console/schedules.py`;
  - las rutas del Playground y del informe, y `api/admin/tenants.py`.

  Después, `uv run python scripts/export_openapi.py`, `pnpm gen` en `apps/mobile` y `./scripts/verify.sh mobile`. T020 en verde. _Requisitos: 1.4, 1.5, 6.5_
- [X] T029 [P] [US1] Consola, pantallas que ya usan la zona del negocio y ahora toman `clock`:
  - `components/reservas/model/dates.ts` (`localClock`, `fromMinutes` para mostrar, `instantLocal`);
  - las etiquetas de `timeOptions` (`reservas/model/hours.ts`) y sus desplegables;
  - `components/schedules/when-model.ts`;
  - `components/builder/quality-model.ts` (sin `hourCycle: "h23"` fijo);
  - (la ficha, con su selector de formato, es T077).

  Vitest de cada modelo en 12 h y 24 h. _Requisitos: 1.4_
- [X] T030 [P] [US1] `TimeField` en `packages/ui/src/components/time-field.tsx`:
  - acepta lo que acepta `parseTimeSaid`;
  - al salir, muestra el formato del negocio;
  - una entrada ambigua («3») pide «¿mañana o tarde?» y no guarda;
  - `value` en `HH:MM`;
  - accesible: `label`, error con `aria-describedby` y foco visible.

  Sustituye a los cuatro `<input type="time">`:
  - `clients/new/hours-field.tsx`;
  - `business/sections/shift-editor.tsx`;
  - `schedules/new-schedule-sheet.tsx`;
  - `agent-tools/agent-settings-form.tsx`, cuyo `settings-schema.ts` deja de decir «Use HH:MM (24 h)».

  Vitest del componente con «3pm», «3 de la tarde», «15:00», «3:00 p. m.» y «3». _Requisitos: 2.2, 1.4_
- [X] T031 [P] [US1] App:
  - `src/api/reservas.ts` lee `clock` de `SettingsOut`;
  - `src/lib/reservas-model.ts` (`hhmm` para mostrar) y `features/reservas/format.ts` (`when`) usan `clock.gen.ts`;
  - `src/api/endpoints.ts` expone `business.clock` de `/console/lite/me`.

  Jest en 12 h y 24 h. _Requisitos: 1.4_
- [X] T032 [US1] `apps/api/scripts/recompile_12h.py`, el paso de despliegue único (research D13):
  - recorre los negocios cuyo `business_clock(country, chosen=time_format) == "12h"` y fija el contexto de cada uno. Al desplegar, `time_format` es `NULL` en todos, así que son los de los 23 países;
  - por cada uno, `content_rev = await bump_content_rev(session)` y `recompile_active_versions(session, content_rev=content_rev)`, como hace `services/business/writes.py:440-441`. Sin versión nueva, sin pasada de pruebas y con aviso al worker;
  - `--dry-run` lista negocio, país, partner y agentes sin escribir, y marca los agentes cuyas instrucciones piden otro formato (la regla de `incoherences()` de T026). Es la lista que usa T078.

  Prueba en `apps/api/tests/integration/test_091_recompile_12h.py`:
  - solo toca negocios en 12 h;
  - no crea `agent_configs` nuevas;
  - no cambia el prompt de uno en 24 h;
  - la fila de compilación guardada es la del prompt nuevo: el insert es `on_conflict_do_nothing`, así que un `content_rev` repetido dejaría la vieja;
  - ninguna suite de pruebas del agente queda «desactualizada» (`mark_stale` y `mark_client_stale` no se llaman).

  _Requisitos: 1.4, 3.1_
- [ ] T033 [US1] Casos de evaluación de horas, guardados y probados, y su pasada real.
  1. **Primero, la prueba en rojo** en `apps/api/tests/unit/test_091_hour_cases.py`. Falla si `HOUR_CASES` no tiene exactamente un caso de cada forma de 2.1 («3pm», «3 pm», «3:00 p. m.», «3 de la tarde», «15:00») y los dos de 2.3, cada uno con su llamada esperada.
  2. **Los casos** en `apps/api/src/nexus_api/services/testing/hour_cases.py`:
     - las cinco formas → `reservas.create(time="15:00")` y respuesta con «3:00 p. m.»;
     - «a las 3», con un horario de 9:00 a 19:00 → 15:00;
     - «a las 10», con un horario de 9:00 a 23:00 → pregunta.
  3. **La pasada real** (cuesta modelo; fuera de la suite): `apps/api/scripts/eval_091_hours.py` corre `HOUR_CASES` contra el modelo real, con un negocio de prueba en VE en staging. Resultados, sin teléfonos, en `specs/091-horas-y-recordatorios/evidence/evaluacion-horas.md`.

  Si un caso falla en la pasada real, se reabre D4 antes de seguir. _Requisitos: 2.1, 2.3_

#### El formato elegido en la ficha (añadido tras la revisión de Luis)

- [X] T075 [P] [US1] Pruebas en rojo en `apps/api/tests/integration/test_091_time_format.py`, contrato de [contracts/api-fields.md](contracts/api-fields.md) §La ficha:
  - `GET …/business/basics` de un negocio en VE sin elección: `time_format == "country"`, `country_clock == "12h"`, `clock == "12h"`, `clock_example == "3:00 p. m."`; en ES, «24h» y «15:00»;
  - `PUT` con `time_format: "12h"` en un negocio en ES: la respuesta trae `clock == "12h"` y `clock_example == "3:00 p. m."`; `load_clock` da «12h»; `business_profiles.time_format == "12h"`;
  - `PUT` con `"country"` vuelve a `NULL`; un `PUT` sin `time_format` no lo cambia; `"13h"` da 422 `field: "time_format"`;
  - el cambio llama a `recompile_active_versions` sin crear `agent_configs` nuevas ni pasada de pruebas, y publica `PROMOTE_CHANNEL` solo después de confirmar (1.7);
  - un `PUT` que cambia el país de ES a VE, sin `time_format`, hace lo mismo: recompila y publica (1.7, sin esperar a US4);
  - aislamiento (garantía 5): elegir «12 h» en A no cambia `load_clock` ni el prompt de B, en el mismo proceso;
  - un usuario sin permiso de edición de la ficha recibe lo mismo que hoy al editarla.

  _Requisitos: 1.5, 1.6, 1.7_
- [X] T076 [US1] El formato elegido en la API:
  - `db/models/business.py`: `BusinessProfile.time_format` (varchar(3), nula) con «`time_format IS NULL OR time_format IN ('12h','24h')`» (`ck_business_profiles_time_format`);
  - la columna y su CHECK van en la migración de T040. Si US1 sale antes que US2, esta tarea crea la migración con solo esta columna y T040 toma el número siguiente (T001);
  - `services/business/profile_edits.py` (research D9): `_recompile_and_announce` (`bump_content_rev` + `recompile_active_versions` y `PROMOTE_CHANNEL` al confirmar) y `set_business_clock(session, tenant_id, chosen, *, actor)`, que escribe la columna y la llama. `update_basics` llama a `set_business_clock` cuando viene `time_format`, y a `_recompile_and_announce` cuando cambia el país;
  - `api/console/schemas_business_sections.py`: `BasicsIn.time_format: Literal["country", "12h", "24h"] | None` y `BasicsOut.time_format`, `country_clock`, `clock` y `clock_example`; `api/console/business.py` (`_basics_out`, `put_basics`);
  - `load_clock` (T006) pasa `chosen=time_format`.

  Después, `uv run python scripts/export_openapi.py`, `pnpm gen` en `apps/mobile` y `./scripts/verify.sh mobile` (un esquema nuevo rompe `test-mobile` aunque la app no lo use). T075 en verde. _Requisitos: 1.5, 1.6, 1.7_
- [X] T077 [P] [US1] Consola, `components/business/sections/basics-section.tsx`: el selector «Formato de hora» junto al país y la zona, con «Según el país (12 h)», «12 h» y «24 h» y el ejemplo de la elegida (contrato §La ficha). Textos en `i18n` de la ficha (es y en). El 422 va junto al campo. Vitest en `components/business/sections/__tests__/basics-time-format.test.tsx`: los cinco estados (cargando, sin país → «Según el país (24 h)», error 422, parcial sin `country_clock`, ideal) y que guardar «12 h» manda `time_format: "12h"`. Depende de T076. _Requisitos: 1.5, 1.6_

**Checkpoint**: US1 funciona sola. Jemma dice «3:00 p. m.» en el turno, en las herramientas, en el horario y en los avisos.

---

## Fase 4: User Story 2 — Recordatorios a la hora que elige cada cliente (P1)

**Goal**: dos avisos configurables en Servicios, con la franja sin avisos que elige cada cliente, el mínimo de 1 h, la petición a mano y el historial; los clientes que ya existen, sin cambios que no elijan.

**Independent Test**: con el reloj fijado, reservas a distintas distancias de la cita; se comprueba qué avisos salen, cuándo y con qué texto ([quickstart.md](quickstart.md) §3).

### Tests (en rojo primero; las de hoy se reescriben antes de tocar `automation.py`)

- [X] T034 [P] [US2] `apps/api/tests/unit/test_091_notice_plan.py`, la función pura `notice_plan(res, settings, clock, now)` con reloj fijo y zona de Caracas. Casos:
  - los seis escenarios de la Historia 2;
  - el primer aviso movido al final de la franja (8:00 por defecto) que queda pegado al segundo (`next_to_second`);
  - la cita antes de las 9:00 sin hueco (`night`);
  - una franja propia de 22:00 a 7:00 (escenario 7 de la Historia 2): un aviso cuya hora cae a las 3:00 sale a las 7:00; uno a las 21:30 sale a las 21:30; con una cita a las 7:45, el de las 3:00 no sale (`night`);
  - la franja de los márgenes: 18:00–5:00 y 23:00–11:00 se comportan igual que la de por defecto;
  - la franja cambiada con un aviso esperando: a las 7:00 el final pasa de 8 a 6 → el aviso que caía a las 3:00 queda `late` (su `send_at` es ahora las 6:00); con el final pasado de 8 a 9, sale a las 9:00;
  - `under_one_hour`;
  - `booked_after` medido contra `due = starts_at - N h` (no contra la hora movida), tanto para una reserva creada después como para una **movida** después (último evento `moved`);
  - `asked_by_hand` con una petición a mano a las 10:58 para un aviso de las 11:00, y también una hecha **después** de la hora del aviso;
  - `late`:
    - el segundo aviso encendido a las 14:00 para una cita a las 18:00, cuya hora eran las 12:00;
    - el primer aviso subido de 24 a 72 h, para citas cuya hora de 72 h ya pasó;
    - el cron que mira a las 20:50 + 16 min un aviso de las 20:50;
  - la franja con el reloj real: `send_at` 20:55 y `now` 21:05 → `late`, aunque solo pasaron 10 min; con `now` 20:58 → `will_send`. Con la franja desde las 22:00, `now` 21:05 → `will_send`. En Aforo, con `now` 21:05 → `will_send` (sin franja);
  - un cambio de hora (`Europe/Madrid`, último domingo de octubre): `N h` son horas reales.

  _Requisitos: 5.4, 5.5, 5.6, 5.7, 5.8, 5.14_
- [X] T035 [P] [US2] Reescribir `apps/api/tests/unit/test_reservations_settings.py`:
  - `test_services_only_confirm_a_day_before` desaparece (lo sustituyen los avisos);
  - `apply_defaults` en Servicios deja `second_notice_enabled=True`;
  - una fila migrada (servidor por defecto) queda `first_notice_enabled=True`, `first_notice_hours=24`, `second_notice_enabled=False`, `quiet_from_hour=21` y `quiet_until_hour=8`;
  - `apply_patch` rechaza `first.hours` fuera de «`BETWEEN 12 AND 72`», `second.hours` fuera de «`BETWEEN 2 AND 12`», `second >= first` con los dos valores ya aplicados, `quiet.from` fuera de «`BETWEEN 18 AND 23`» y `quiet.until` fuera de «`BETWEEN 5 AND 11`», cada uno con su `field`;
  - `quiet.enabled` no existe: la franja no se apaga;
  - en Aforo rechaza `notices`.

  _Requisitos: 5.1, 5.6, 5.11, 5.13_
- [X] T036 [P] [US2] Reescribir `apps/api/tests/integration/reservas/test_worker_crons.py`. Las pruebas que hoy fijan 24 h (94–206, 434–459) pasan a probar:
  - las claves `notice1:{id}:{epoch}` y `notice2:{id}:{epoch}`, una vez por reserva, por aviso y por hora (5.3);
  - el tipo según los dos interruptores (5.2), con los dos apagados sin aviso;
  - `booked_after` (5.4);
  - una fila `ask:{id}:auto` o `reminder:{id}` previa, en cualquier estado, cuenta como primer aviso. Una pasada sobre una base «del día del despliegue» (filas antiguas, ajustes migrados) **no encola ningún `pending`** (5.12);
  - la petición a mano frena en Servicios y en Aforo (5.8);
  - Aforo sigue con `confirm_when` y `release_unconfirmed` como hoy (5.13);
  - una reserva movida tiene claves nuevas (5.9);
  - cada decisión de no enviar deja una fila `skipped` con `skip_reason`, un evento `notice_skipped {notice, why}` y el log `reservas.notice.skipped` (5.10);
  - un `PATCH` que enciende el segundo aviso, seguido de una pasada del cron, no encola ningún `pending` para las reservas cuyo `send_at` pasó hace más de 15 min: quedan `late` (5.14);
  - un negocio con la franja de 22:00 a 7:00 encola con `send_at` a las 7:00 el aviso que caía a las 3:00, y otro negocio con la de por defecto, a las 8:00, en la misma pasada (5.6).

  _Requisitos: 5.2, 5.3, 5.4, 5.6, 5.8, 5.9, 5.10, 5.12, 5.13, 5.14, CE-003_
- [X] T037 [P] [US2] Reescribir `apps/api/tests/integration/reservas/test_worker_outbox.py`:
  - un aviso preparado a las 23:59 y enviado a las 00:01 dice «hoy a las…» (4.2);
  - una fila con `for_starts_at` distinto de la hora de la reserva sale `stale`, sin evento (5.9);
  - el remitente mira la hora antes de cada intento (5.6, 5.14):
    - una fila `pending` con `send_at` 20:58 que el remitente toma a las 21:01 → `skipped` / `late`, con `notice_skipped`, y no se escribe ningún `Message`. Con la franja del negocio desde las 22:00, la misma fila sale;
    - un reintento cuyo `next_attempt_at` cae a `send_at` + 16 min → `late`, no `failed`, y `last_error` se conserva;
    - una fila `pending` sin `notice` (anterior al despliegue) no pasa por esta regla;
  - `reminder_sent`, `notified` y el `confirmation_requested` automático llevan `data.notice` (5.10);
  - el segundo aviso fuera de la ventana sale por plantilla con `{{cuando}}` = «hoy a las 4:00 p. m.» en VE (4.3).

  _Requisitos: 4.2, 4.3, 5.6, 5.9, 5.10, 5.14_
- [X] T038 [P] [US2] `apps/api/tests/integration/reservas/test_api_services.py`, contrato de [contracts/reservas-settings.md](contracts/reservas-settings.md):
  - `GET` con `notices` (con `min`/`max` y `quiet` con sus márgenes) en Servicios y sin `notices` en Aforo;
  - `PATCH` parcial;
  - 412 con `If-Match` viejo;
  - los cinco 422 con su `field` y su mensaje, y el 422 de `quiet.enabled`;
  - un usuario de la app con el módulo `reservas` puede, igual que hoy (aclaración 3).

  _Requisitos: 5.1_
- [X] T039 [P] [US2] `apps/api/tests/integration/test_091_migration.py`: `upgrade` sobre filas existentes deja los valores de [data-model.md](data-model.md) §1. Los CHECK nuevos rechazan `first_notice_hours = 11`, `second_notice_hours = 13`, `second >= first`, `quiet_from_hour = 17` y `quiet_until_hour = 12`. `notice_skipped` cabe en `ck_reservation_events_kind`. Una fila con `notice` y sin `send_at` no entra. `business_profiles.time_format = '13h'` no entra, y las fichas que ya existen quedan con `NULL`. `downgrade` vuelve atrás sin perder filas. _Requisitos: 5.1, 5.11, 5.12, 5.14_

### Implementation

- [X] T040 [US2] Migración `apps/api/alembic/versions/02NN_horas_y_avisos.py` (número de T001):
  - **`reservation_settings`:**
    - `first_notice_enabled boolean NOT NULL DEFAULT true`, `first_notice_hours smallint NOT NULL DEFAULT 24`;
    - `second_notice_enabled boolean NOT NULL DEFAULT false`, `second_notice_hours smallint NOT NULL DEFAULT 6`;
    - `quiet_from_hour smallint NOT NULL DEFAULT 21`, `quiet_until_hour smallint NOT NULL DEFAULT 8`;
    - `ck_reservation_settings_first_hours` («`first_notice_hours BETWEEN 12 AND 72`»), `ck_reservation_settings_second_hours` («`second_notice_hours BETWEEN 2 AND 12`»), `ck_reservation_settings_second_before_first` («`second_notice_hours < first_notice_hours`»), `ck_reservation_settings_quiet_from` («`quiet_from_hour BETWEEN 18 AND 23`») y `ck_reservation_settings_quiet_until` («`quiet_until_hour BETWEEN 5 AND 11`»).
  - **`reservation_outbox`:**
    - `notice smallint NULL` con «`notice IS NULL OR notice IN (1, 2)`»;
    - `for_starts_at timestamptz NULL` con «`(notice IS NULL) = (for_starts_at IS NULL)`»;
    - `send_at timestamptz NULL` con «`(notice IS NULL) = (send_at IS NULL)`».
  - **`ck_reservation_events_kind`**, reescrito con `notice_skipped`.
  - **`business_profiles.time_format`** con su CHECK, si T076 no la creó ya en una migración propia.

  No inserta ni cambia filas. T039 en verde. _Requisitos: 5.1, 5.11, 5.12, 5.14_
- [X] T041 [US2] `apps/api/src/nexus_api/db/models/reservation.py`: las columnas y los CHECK de T040, `EVENT_KINDS` con `notice_skipped`, y `NOTICE_SKIP_REASONS = ("booked_after", "under_one_hour", "night", "next_to_second", "asked_by_hand", "late")` y `LATE_AFTER = timedelta(minutes=15)`. _Requisitos: 5.1, 5.10, 5.14_
- [X] T042 [US2] `apps/api/src/nexus_api/services/reservations/settings.py`:
  - `apply_defaults`: `second_notice_enabled=True` en Servicios;
  - `apply_patch` con `notices.{first,second}.{enabled,hours}`, `notices.quiet.{from,until}` y los errores de [contracts/reservas-settings.md](contracts/reservas-settings.md);
  - quitar la regla «services confirm 24h before».

  T035 en verde. _Requisitos: 5.1, 5.6, 5.11, 5.13_
- [X] T043 [US2] `apps/api/src/nexus_api/api/console/lite/reservas_schemas.py` (`SettingsOut.notices` con `quiet` y sus márgenes, `SettingsPatchIn.notices` con `quiet.{from,until}` y `extra="forbid"`) y `api/console/lite/reservas.py` (`_settings_out`). T038 en verde. _Requisitos: 5.1_
- [X] T044 [US2] `apps/api/src/nexus_api/services/reservations/automation.py`:
  - `notice_plan` (research D11, pasos 1–7), con la franja de los ajustes del negocio, y `on_time(send_at, now, clock, settings)`, la regla del paso 7, que usan el cron y el remitente;
  - `request_confirmations`: candidatas con `now < starts_at <= now + first_notice_hours`, dos avisos, sin filas de las claves de ese aviso y hora, más las claves antiguas para el primero;
  - `enqueue_once` con `notice`, `for_starts_at` y `send_at`;
  - las decisiones de no enviar, como filas `skipped` con `skip_reason`, un evento `notice_skipped` y el log `reservas.notice.skipped` con `tenant_id`, `reservation_id`, `notice` y `why`;
  - `mark_skipped`: `notice_skipped` para los seis motivos nuevos, `notify_failed` para los de hoy;
  - `_still_applies`: `stale` si `for_starts_at != starts_at`;
  - antes de cada intento (en `compose` o justo antes, desde `_deliver` de `apps/worker/src/nexus_worker/streams/reservation_outbox_cron.py`): una fila con `notice` que ya no está `on_time` pasa a `skipped` / `late` con `notice_skipped`, sin escribir `Message`;
  - `mark_sent` y `confirmation_requested` con `data.notice`;
  - Aforo por el mismo `notice_plan`, con un aviso, sin franja y con los pasos 6 y 7 (`late`).

  Sin cron nuevo ni cadencia nueva. T034, T036 y T037 en verde. _Requisitos: 4.2, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 5.12, 5.13, 5.14_
- [X] T045 [P] [US2] Consola:
  - `components/reservas/settings/services-settings.tsx`: el grupo «Cuándo avisar», con «Primer aviso» y «Segundo aviso», cada uno con su interruptor y un desplegable de horas entre `min` y `max` del servidor; y «Sin avisos de noche», con dos desplegables, «Desde» y «Hasta», entre los márgenes de `quiet`, con las horas en el formato del negocio (`timeSaid`) y sin interruptor. Una línea explica que un aviso que cae dentro sale al final de la franja. El error 422 va junto al campo, con `field`.
  - Los dos interruptores de hoy se quedan, sin «24 horas antes», en `i18n/lanes/reservas.ts`.
  - `components/reservas/model/events.ts` y `booking-detail.tsx`: `notice_skipped` y «Primer/Segundo aviso» según `data.notice`; un evento sin `notice` se pinta como hoy.

  Vitest nuevo en `components/reservas/settings/__tests__/services-settings.test.tsx` (los cinco estados: cargando, vacío/Aforo sin avisos, error 422 y 412, parcial con un aviso apagado, ideal; la franja en 12 h y en 24 h) y en `model/__tests__/vocab.test.ts`. _Requisitos: 5.1, 5.2, 5.6, 5.10_
- [X] T046 [P] [US2] App:
  - `features/reservas/settings.tsx`: el grupo «Recordatorios» con los dos avisos y sus horas, y la franja sin avisos («Desde» y «Hasta»);
  - `src/api/reservas.ts`: mapeo de `notices` (con `quiet`), PATCH y 422 con `field`;
  - `src/i18n/v13-reservas.{es,en}.ts` y `reservas.{es,en}.ts` sin «24 horas antes»;
  - el historial de la ficha de reserva con `notice_skipped` y el número de aviso.

  Jest en `features/reservas/__tests__/`. `pnpm gen` (textos de consola) y `./scripts/verify.sh mobile` en verde. _Requisitos: 5.1, 5.6, 5.10_
- [X] T047 [US2] Nota de enmienda en `specs/043-reservas/spec.md`, junto a la aclaración «¿Cuándo?» y a los requisitos 2.5 (el recordatorio de 24 h; antes se citaba por error el 5.5) y 7.1: «Enmendado por la spec 091 (2026-12-03): dos avisos configurables y una franja sin avisos que elige cada cliente…», con el enlace. Va en el mismo commit que T044. _Requisitos: 5.1_

**Checkpoint**: US2 funciona sola. Una reserva de anoche para hoy recibe el segundo aviso, y el despliegue no manda nada.

---

## Fase 5: User Story 3 — Las pantallas cuentan el día del negocio (P2)

**Goal**: toda pantalla con días o con horas de un negocio usa su zona y su formato, también vista desde otra zona. Las listas del panel que mezclan negocios, en UTC rotulado.

**Independent Test**: con el reloj a las 01:30 UTC (21:30 de Caracas), cada pantalla muestra el día de Caracas, desde un navegador en Madrid y desde el servidor ([quickstart.md](quickstart.md) §5).

### Tests (en rojo primero)

- [X] T048 [P] [US3] `apps/api/tests/unit/test_091_screen_days.py`, con el reloj fijo a 01:30 UTC:
  - `console_home` (`tenant_snapshots` cuenta cada negocio en su zona);
  - `lite/usage.py` (días y mes);
  - `lite_home.py` (ritmo del saldo);
  - `partner_panel.py` (mes);
  - `improvement/suggestions.py` (lunes en la zona).

  Una conversación a las 21:00 de Caracas cuenta en su día. El presupuesto de pruebas del partner (`api/console/playground.py`, `window.next_start`) sigue en UTC: es de todos sus clientes. _Requisitos: 6.1_
- [X] T049 [P] [US3] Vitest en `apps/console/src/components/__tests__/091-screens.test.tsx`, con `TZ=Europe/Madrid` y `TZ=UTC`:
  - `inbox-model.ts` (`clock`, `dayLabel`, `listTime`, `untilLabel`) en la zona y el formato del negocio;
  - el rótulo «Hora de Caracas» cuando la zona difiere de la del navegador (6.3);
  - la pantalla que no recibe zona dice que no la sabe (6.5);
  - `usage-v2.tsx` corta el mes en la zona;
  - `agent-improvements.tsx:322` pinta la semana sin moverla de día;
  - `budget-bar.tsx` pinta el reinicio del presupuesto del partner en UTC con rótulo («1 sept. (UTC)»), no el 31 de agosto;
  - un render en servidor (`renderToString`) con `TZ=UTC` da el mismo HTML que con `TZ=Europe/Madrid` (6.4).

  _Requisitos: 6.1, 6.2, 6.3, 6.4, 6.5_
- [X] T050 [P] [US3] Jest en `apps/mobile/src/features/__tests__/091-screens.test.ts`:
  - `waitlist.tsx` `joinedWhen` da «hoy, 9:15 p. m.» en VE;
  - `api/reservas.ts` ya no cae en «America/Santiago»: sin zona, el aviso de zona desconocida;
  - la Bandeja y la conversación (`features/inbox/model.ts`, `thread/bubble.tsx`, `conversacion/[id]/contacto.tsx`) pintan en la zona del negocio.

  _Requisitos: 6.2, 6.5_
- [X] T051 [P] [US3] Vitest en `apps/admin/src/lib/__tests__/091-format.test.ts`:
  - las páginas de un negocio (`tenants/[id]/conversations`, `message-bubble.tsx`, `channels/opt-outs.tsx` y `api/page.tsx`) pintan en su zona y formato;
  - las listas que mezclan negocios pintan en UTC con rótulo;
  - `lib/tickets.ts` deja de fijar `Europe/Madrid`.

  _Requisitos: 6.2_
- [X] T052 [P] [US3] `apps/api/tests/unit/test_091_invitation_email.py`: `EXPIRES_ON` es el día de la zona del negocio invitado. _Requisitos: 6.6_

### Implementation

- [X] T053 [US3] Backend de días: `services/console_home.py` (la zona de cada negocio en `tenant_snapshots` y `date_trunc('day', timezone(:zone, …))`), `api/console/lite/usage.py`, `services/lite_home.py`, `services/partner_panel.py` y `services/improvement/suggestions.py`. El presupuesto de pruebas no cambia en el backend. T048 en verde. _Requisitos: 6.1_
- [X] T054 [US3] `packages/ui/src/lib/format.ts`:
  - `formatDateTime` y `formatDate` aceptan `{timeZone, clock}`;
  - un componente `ZoneNote` («Hora de Caracas») en `packages/ui/src/components/`, que solo aparece si la zona difiere de la del navegador, y que el servidor no pinta, para que no haya parpadeo.

  Lo de cuenta y sistema sigue sin zona. _Requisitos: 6.2, 6.3, 6.4_
- [X] T055 [US3] Consola, Bandeja:
  - `components/inbox/inbox-model.ts` y sus usos (`contact-panel.tsx`, `message-bubble.tsx`, `thread.tsx`, `conversation-row.tsx`, `composer.tsx`) reciben la zona y el `clock`;
  - `app/(console)/inbox/page.tsx` pasa `liteMe().business` a `<InboxView>`;
  - la Bandeja del partner pasa la del cliente.

  _Requisitos: 6.2, 6.3, 6.4_
- [X] T056 [US3] Consola, el resto de pantallas con horas o días de un negocio:
  - `builder/agent-performance.tsx:279`;
  - la auditoría del cliente (`audit/audit-model.ts`; la del partner pinta cada fila en la zona de su negocio);
  - `metrics/metrics-model.ts`, `home/panel-model.ts`, `money/money-model.ts`, `home/home-model.ts` y `lite/lite-model.ts`;
  - `usage/usage-v2.tsx`, `clients/v2/client-v2-model.ts` (`periodLabel`), `builder/agent-improvements.tsx` y `playground/budget-bar.tsx`;
  - `business/sections/special-dates-section.tsx` (`todayIn`, sin caer en el navegador).

  T049 en verde. _Requisitos: 6.1, 6.2, 6.5_
- [X] T057 [US3] App:
  - `features/inbox/model.ts`, `thread/bubble.tsx`, `thread/control.tsx` y `app/conversacion/[id]/contacto.tsx`;
  - `features/reservas/waitlist.tsx`, `sheet.tsx` (`historyTime`) y `api/reservas.ts` (fuera «America/Santiago»);
  - `lib/panel-model.ts` y `features/home/tiles.tsx` (mes del negocio).

  Los «desde» del `OfflineBanner` siguen en la hora del teléfono. T050 en verde. _Requisitos: 6.1, 6.2, 6.5_
- [X] T058 [US3] Panel: `lib/format.ts` (`fullDateTime(at, {timeZone, clock})` y `utcDateTime` rotulado), las páginas de un negocio y las listas mezcladas. `lib/tickets.ts` deja de fijar `Europe/Madrid` y pasa a UTC con rótulo. T051 en verde. _Requisitos: 6.2_
- [X] T059 [US3] `services/client_invitation_email.py`: `expires_at.astimezone(zone).date()`. T052 en verde. _Requisitos: 6.6_

**Checkpoint**: US3 funciona sola. A las 9:30 p. m. de Caracas, nada cae en «mañana».

---

## Fase 6: User Story 4 — Una sola zona por negocio (P3)

**Goal**: la zona y el país se cambian en un sitio y llegan a todo: el negocio, la ficha, el prompt activo y el worker.

**Independent Test**: se cambia la zona desde cada sitio que la cambia, y el negocio, la ficha y el prompt compilado dicen la misma ([quickstart.md](quickstart.md) §6).

### Tests (en rojo primero)

- [X] T060 [P] [US4] `apps/api/tests/unit/test_091_zone_single_writer.py`: barrido con `ast` de `apps/*/src`. Toda asignación a `.timezone` de un `Tenant` o un `BusinessProfile` fuera de `set_business_zone` falla, salvo un inventario cerrado de altas (la creación del negocio y la de la ficha), con techo. Lo mismo para `.time_format` fuera de `set_business_clock`. _Requisitos: 7.3, 1.7_
- [X] T061 [P] [US4] `apps/api/tests/integration/test_091_zone_change.py`:
  - un cambio de zona desde `api/admin/tenants.py`, desde la ficha (`update_basics`) y desde el alta de la consola deja `tenants.timezone == business_profiles.timezone`;
  - recompila el prompt activo (`recompile_active_versions` llamado);
  - publica `PROMOTE_CHANNEL` solo después de confirmar;
  - un cambio de país hace lo mismo.

  _Requisitos: 7.1_
- [X] T062 [P] [US4] `apps/api/tests/unit/test_091_console_policy_zone.py`: sin horario en la ficha, `agent_console_policy` usa la zona del negocio y no «UTC», y el bloque «abierto o cerrado ahora» sale en su formato. _Requisitos: 7.2, 3.1_

### Implementation

- [X] T063 [US4] `set_business_zone(session, tenant_id, zone, *, actor)` en `services/business/profile_edits.py` (research D9). Lo llaman `update_basics`, `api/admin/tenants.py` (sustituye la escritura de la línea ~277 y su `publish`) y el alta de cliente de `api/console/tenants.py`. Un cambio de país pasa por el mismo final. Va después de T076, que ya añadió `set_business_clock` y `_recompile_and_announce` al mismo archivo, y reutiliza esa función. T060 y T061 en verde. _Requisitos: 7.1, 7.3_
- [X] T064 [US4] `services/agent_console_policy.py`: zona del negocio por defecto y `BusinessClock` en el bloque «abierto o cerrado ahora». T062 en verde. _Requisitos: 7.2, 3.1_

**Checkpoint**: las cuatro historias funcionan.

---

## Fase 7: Pulido y entrega

- [X] T065 [P] Documentación, en el mismo commit que el código que describe:
  - `docs/reservas.md`: dos avisos, claves, la franja sin avisos de cada cliente (márgenes y por qué no se apaga), motivos y enmienda de la 043;
  - `docs/agentes.md`: hora del turno, salidas de herramientas y revisión de formato;
  - `docs/ficha-del-negocio.md`: formato por país (la lista de CLDR y de dónde sale), el selector «Según el país / 12 h / 24 h», que recompila, y una sola zona;
  - `docs/consola-lite.md` y `docs/app-movil.md`, si describen horas o ajustes de avisos.

  _Requisitos: —_
- [ ] T066 [P] Puertas de UI del workspace sobre el `TimeField`, los ajustes de avisos con la franja (consola y app), la ficha con su selector de formato y la Bandeja: `ui-states-checklist`, `a11y-audit` (WCAG 2.2 AA), `responsive-audit` (360 px y texto largo en alemán) y `design-tokens`. Ningún 🔴 abierto. _Requisitos: 1.5, 2.2, 5.1_
- [X] T067 `./scripts/verify.sh lint`, `py`, `js` y `mobile` en verde. Incluye `mypy --strict`, la suite del worker (el contrato de crons sin cambios), `next build` y `test-packages`. `/cso` no aplica: no se toca autenticación, secretos, entrada externa ni dependencias. Se dice en el PR. _Requisitos: —_ — Hecho el 2026-12-03: lint, js y mobile en verde; `py` entero no (regla del 2026-11-03), lo tocado sí; revisión de seguridad acotada sin hallazgos (ver commits.md).
- [ ] T068 Staging:
  1. migración;
  2. `recompile_12h.py --dry-run` y luego sin él;
  3. un negocio de prueba con país VE: el turno dice «3:00 p. m.», y una reserva hecha «la noche anterior» recibe el segundo aviso con «hoy a las …»;
  4. Inicio y Consumo a las 9:30 p. m. de Caracas;
  5. los ajustes en la consola, con la franja movida a 22:00–7:00 y vuelta a la de por defecto;
  6. un negocio de prueba con país ES: «12 h» en la ficha → el siguiente turno dice «3:00 p. m.»; «Según el país» → vuelve a «15:00».

  Capturas (sin teléfonos) en `specs/091-horas-y-recordatorios/evidence/`. _Requisitos: 1.4, 1.6, 1.7, 5.1, 6.1, CE-002, CE-004, CE-005_
- [ ] T069 Producción, de camino a `main`:
  1. migración;
  2. `recompile_12h.py --dry-run`: la lista tiene que coincidir con la de T078 (los negocios de los 23 países, menos los que eligieron 24 h desde entonces); luego sin él;
  3. comprobar que en la primera hora no sale ningún aviso con clave `notice1:` para una reserva que ya tenía `ask:{id}:auto` o `reminder:{id}` (Logs Insights por `tenant_id`).

  La app va por tiendas, después de que la API esté en prod. _Requisitos: 1.1, 5.12_
- [X] T070 Nota de KB `[[research/2026-12-03-horas-y-recordatorios-autpro]]` y `nexus-state`: qué salió, qué cambia para Autprod (puede quitar sus líneas de formato del prompt) y lo que queda pendiente. _Requisitos: —_
- [ ] T071 CE-001 y CE-006, dos semanas después del despliegue: en las conversaciones de Jemma, ninguna hora en 24 h dicha por el agente o por un aviso, y ninguna petición de confirmación duplicada. Se cuenta, sin copiar textos, en `evidence/seguimiento.md`. _Requisitos: CE-001, CE-006_
- [X] T072 Correr [quickstart.md](quickstart.md) entero y dejar el resultado en `evidence/quickstart.md`. _Requisitos: —_
- [X] T073 Comprobar que T011 dejó las cifras del medidor, y que el PR las cita. _Requisitos: 5.3_ — Cifras aproximadas en tokens (sin tokenizador en el repo), caracteres exactos; el texto para el PR está en commits.md.
- [X] T074 Guion de commits por unidad en `specs/091-horas-y-recordatorios/commits.md`: mensajes en inglés, convencionales, sin atribuciones. Los ejecuta Luis. _Requisitos: —_
- [ ] T078 Antes del PR a `main`, los negocios que pasan a 12 h (añadida tras la revisión de Luis: no es solo Jemma):
  1. `recompile_12h.py --dry-run` contra prod, solo lectura;
  2. la lista por partner (negocio, país y agentes; sin teléfonos ni textos) en `specs/091-horas-y-recordatorios/evidence/negocios-12h.md`, con los agentes cuyas instrucciones piden otro formato marcados por la regla de D6 (si no, cada negocio que cambia repetiría la contradicción de la v35 de Jemma);
  3. Luis avisa a esos partners: sus horas pasarán a «3:00 p. m.», pueden elegir «24 h» en la ficha cuando salga y, si un agente está marcado, quitar su línea de formato. Se anota a quién y cuándo.

  Sin este paso, T069 no corre. _Requisitos: 1.1, 1.6_

---

## Dependencies & Execution Order

- **Fase 1 → Fase 2 → Fase 2b**: el formateador (T005–T008) bloquea a todas las historias. T009 necesita T021–T023 para ponerse en verde, pero se escribe en rojo al principio.
- **US1 (Fase 3)**: depende solo de la Fase 2.
  - T021–T028 son de backend y van en orden por archivos compartidos (`automation.py` en T027).
  - T029–T031 (front) dependen de T028 (`clock` en la API).
  - T032 depende de T022 y T026. T033 va al final y en staging.
  - T075 se escribe con las demás pruebas; T076 depende de T005, T006 y T028 (`api/console/business.py`); T077, de T076.
- **US2 (Fase 4)**: depende de la Fase 2.
  - T040 → T041 → T042/T043 → T044.
  - T045 y T046 dependen de T043.
  - **Comparte `automation.py` con T027 (US1)**: si se trabajan a la vez, T027 primero (solo cambia `when_text` dentro de `compose`), o una sola persona o sesión hace los dos.
- **US3 (Fase 5)**: depende de la Fase 2 y de T028 (`clock` en la API). T054 antes de T055 y T056.
- **US4 (Fase 6)**: depende de la Fase 2. T063 toca `api/admin/tenants.py`, que T028 también toca, y `profile_edits.py`, que T076 también toca: va después de los dos.
- **Fase 7**: al final. T078 antes del PR a `main`; T069 y T071, después de fusionar.

### Parallel Opportunities

- Fase 2: T003 y T004 a la vez; T006 y T007 a la vez.
- US1:
  - pruebas T012–T020 y T075 todas en paralelo (archivos distintos);
  - T023 (MCP), T021 (worker) y T026 (compilador) en paralelo;
  - T029, T030 y T031 en paralelo tras T028; T077 en paralelo con ellas tras T076.
- US2: T034–T039 en paralelo; T045 y T046 en paralelo.
- US3: T048–T052 en paralelo; T057 y T058 en paralelo con T055 y T056.
- US4: T060–T062 en paralelo.

### Ejemplo: arrancar US1 en paralelo

```text
T012 apps/worker/tests/unit/test_091_now_note.py
T014 apps/mcp/tests/test_091_no_utc_instants.py
T015 apps/mcp/tests/test_091_tool_times.py
T018 apps/api/tests/unit/test_091_format_incoherence.py
T019 apps/api/tests/unit/test_091_business_texts.py
```

## Implementation Strategy

- **MVP = Fases 1, 2, 2b y US1.** Basta para CE-001: Jemma dice «3:00 p. m.» en todo lo que sale del agente y de los avisos. Se puede desplegar sola, con `recompile_12h.py`, una vez avisados los partners de los 23 países (T078).
- **Segundo incremento = US2.** Es la queja del audio (CE-002, CE-003, CE-006). La app llega por tiendas, pero los avisos ya funcionan desde el servidor con la consola.
- **Tercero = US3**, el «día siguiente» de las pantallas (CE-004).
- **Cuarto = US4**, que cierra la causa de las horas en UTC.

Cada incremento pasa `verify.sh` completo antes de fusionar en `develop`.
