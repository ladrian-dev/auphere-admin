# Investigación técnica: Horas del negocio y recordatorios configurables

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **KB**: `[[research/2026-12-03-horas-y-recordatorios-autpro]]`

El porqué (lo que se vio en las conversaciones de Jemma y las decisiones de Luis) vive en la nota de KB. Aquí van solo las decisiones de cómo.

## Lo que hay hoy (leído el 2026-12-03 sobre `develop` d947da25)

### País, zona y formato

- **Tabla de países.** `COUNTRIES` (`services/business/profile.py:80`) es la única. Cada `Country` lleva zonas, moneda, `eu_eea` e idioma; Venezuela es `_c("America/Caracas", "USD")`. `business_language(country)` saca el idioma del país.
- **Dónde vive cada dato.** El país está en `business_profiles.country` (ISO-2, puede faltar). La zona está en `tenants.timezone` (por defecto «UTC») y en `business_profiles.timezone`. `hours.load_hours` lee primero la del negocio y luego la de la ficha; no hay un tercer almacén.
- **El reloj de 24 h, por todas partes.** El backend lo escribe con `strftime("%H:%M")` o `f"{h:02d}:{m:02d}"`; la consola y la app, con `hourCycle: "h23"` o a mano.

| Dónde | Qué escribe |
|---|---|
| `worker/runtime/turn_clock.py` (`now_note`) | la hora del turno del agente |
| `worker/runtime/console_context.py:59-60` (`_clock`) | la hora del turno del compañero de consola (zona de la persona; fuera de alcance, ver D4) |
| `services/business/hours.py` (`_fmt`, `_WORDS["shift"]`, `phrase`, `shifts_text`) | la frase del horario |
| `services/business/compilation.py` (122, 209, 238) | el horario y las fechas especiales del prompt |
| `services/agent_console_policy.py` (254, 289) | el bloque «abierto o cerrado ahora» |
| `services/reservations/automation.py` (444, 459, `when_text`) | los avisos |
| `services/reservations/views.py:42`, `core.py:858`, `calendar.py:61` | textos de reservas |
| `services/reservations/templates.py:155` (`_EXAMPLES`) | el ejemplo que va a Meta: «el jueves 23 a las 20:30» |
| `api/console/lite/reservas.py` (1039, 1117, 1138, 1170, 1280, 1291, 1420) | la consola lite |
| `services/push_texts.py:193` | los push al dueño |
| `api/console/audit_words.py:304` | la auditoría |
| `services/email_catalog.py` (`format_day_es`/`format_day_en`) | los correos |
| `services/business_hours.py` (84, 187, 201, 231) | `business_hours_label`, la etiqueta de horario de la app |
| mcp `reservas/tools.py` (177–178, 528–546) | lo que devuelven las herramientas |
| worker `simulation/world.py` (152, 187, 218) y `registry.py` (383–412) | la simulación de la evaluación |

### Herramientas del agente

Barrido de los `schemas.py` del MCP: cinco modelos de salida llevan un `datetime`.
- `reservas.BookingBrief.starts_at`: UTC, al lado de `start`/`end` locales.
- `client.HistoryAppointment.starts_at`: UTC y nada más.
- `notification.ScheduleReminderOutput.run_at`. Además, la entrada lee como UTC un `run_at` sin desfase (`notification/tools.py:632`).
- `booking.AvailableSlot` y `booking.AppointmentBrief` (`starts_at`, `ends_at`). Ese servidor corta `from_date`/`to_date` en UTC (388, 393), igual que `commission.*`.

Quién lee `starts_at` de un sobre de herramienta: solo la simulación de la evaluación (`registry.py:383-406`, `world.py:47`), que guarda su propio `starts_at` UTC. Ni el worker real ni la consola lo leen de un resultado de herramienta: `apps/console/src/lib/backend/reservas.ts` usa el `starts_at` de la API de Reservas, que no cambia.

Las notas de herramientas ya usadas (`pipeline.py:3058`) dicen «HH:MM UTC».

### Pantallas

- **Días en UTC en el backend:**
  - `console_home.py` (271, `date_trunc` sobre `timezone('UTC', …)`).
  - `lite/usage.py` (157, 331, 338).
  - `lite_home.py`: corta «hoy» en la zona (103–106), pero el ritmo del saldo usa `now.date()` UTC (187, 195, 302).
  - `partner_panel.py:190` (mes) y `improvement/suggestions.py:169` (lunes).
  - `tenant_snapshots` ya hace una consulta por negocio.
- **Formateadores del front.**
  - `packages/ui/src/lib/format.ts` (`formatDateTime`, `formatDate`, `formatRelative`) no recibe zona: pinta en la del proceso (UTC en el servidor) o la del navegador.
  - La consola tiene una decena de helpers propios: `inbox-model.ts`, `reservas/model/dates.ts`, `schedules/when-model.ts`, `builder/quality-model.ts`, `audit/audit-model.ts`, etc. Solo los de Reservas, programaciones y el Playground usan la zona del negocio, y todos en 24 h.
  - La app tiene `lib/format.ts` (`clock` sin zona), `features/reservas/format.ts` y `lib/reservas-model.ts` (`hhmm`, `wallClock`). Cae en «America/Santiago» si falta la zona (`api/reservas.ts:305, 498, 502`).
  - El panel tiene `lib/format.ts` con `ES_DTF` sin zona.
- **Cómo llega la zona a cada front:**
  - Consola del partner: por cliente (`ClientDetailV2.timezone`/`country`, `Basics`, `ReservasSettings.timezone`, `SchedulePage.timezone`, el Playground, el informe). No en la sesión.
  - Consola lite y app: `LiteMe.business {timezone, hours, hours_label}`, sin país. La Bandeja lite no pasa la zona a `<InboxView>`.
  - Panel: `Tenant.timezone`, que solo se muestra como texto.
  - Nadie recibe hoy el formato.
- **Horas escritas a mano en la consola.** Cuatro `<input type="time">` nativos: `clients/new/hours-field.tsx`, `business/sections/shift-editor.tsx`, `schedules/new-schedule-sheet.tsx` y `agent-tools/agent-settings-form.tsx`. El resto son desplegables (`timeOptions`) o fichas de huecos. La app no deja escribir horas.
- **Correos.** `client_invitation_email.py:42` escribe `EXPIRES_ON` con el día UTC.

### Zona en tres sitios

- `profile_edits.update_basics` escribe la zona en el negocio y en la ficha (232–233).
- `api/admin/tenants.py:277` solo la escribe en el negocio y publica `PROMOTE_CHANNEL`.
- `agent_console_policy.py:71` cae en «UTC» por defecto.
- El worker guarda la zona en el `AgentBundle` (`agent_loader.py:98`, `282–288`).

### Recordatorios (circuito completo)

- **Ajustes.** `ReservationSettings` (`db/models/reservation.py:134-144`):
  - `reminder_enabled` y `confirm_enabled`, los dos encendidos por defecto;
  - `confirm_when` ∈ {`24h`, `same_day_12`, `3h`}, con un CHECK en la base;
  - `release_unconfirmed`, `version` y `updated_by`.

  `apply_patch` (`services/reservations/settings.py:173-219`) obliga a `24h` en Servicios. Una sola ruta, `PATCH /console/lite/reservas/settings`, sirve a la consola y a la app, con `If-Match` y 412. La protege `lite_scope("reservas")`, sin comprobar el rol.
- **Cuándo y qué.** `automation.request_confirmations` (183–237), dentro de `tick`, que lanza el cron `reservations-cron` cada 60 s:
  - Servicios avisa siempre 24 h antes (`ask_at`, 100–103).
  - El tipo lo decide `automatic_kind`: pide confirmación si `confirm_enabled` y la reserva está pendiente; recuerda si `reminder_enabled` (confirmada, o pendiente sin confirmación).
  - Se salta el aviso si la reserva se creó después de su hora (214) o si `confirmation_requested_at >= due` (216).
  - Las claves son `ask:{id}:auto` y `reminder:{id}`. Cualquier fila con una de las dos, en cualquier estado, frena otro aviso.
- **Texto.** Se escribe **al enviar**: `compose()` (552–627) lo llama `reservation-outbox-cron` (cada 10 s) en cada intento, con el `starts_at` del momento. `when_text` escribe «el {día} {n} a las {HH:MM}». El texto queda fijo en un `Message(PENDING)`.
- **A mano.** `POST …/bookings/{id}/request-confirmation` (`core.py:1090-1099`):
  - pone `confirmation_requested_at = now`;
  - escribe `confirmation_requested` con la persona como actor;
  - encola `ask:{id}:{epoch}`.

  No frena al automático si fue antes de su hora: es el duplicado del 24-nov. No hay recordatorio a mano.
- **Mover.** `move_booking` cambia `starts_at` en la misma fila, sin tocar la cola ni `confirmation_requested_at`. Una fila automática ya hecha frena todo aviso para la hora nueva.
- **Historial.**
  - `confirmation_requested`, `reminder_sent`, `notified` y `notify_failed {kind, why}`, todos sin decir qué aviso.
  - Las listas `EVENT_KINDS` y `OUTBOX_KINDS` tienen un CHECK en la base.
- **Plantillas.** Hay dos: `reserva_pide_confirmacion` («Te esperamos {{cuando}} en {{negocio}}…») y `reserva_recordatorio` («…tu reserva {{cuando}} en {{negocio}}…»). Las dos admiten «hoy a las…», «mañana a las…» y «el viernes 4 a las…» sin tocar el cuerpo.
- **Pantallas de ajustes.**
  - Consola: `reservas/settings/services-settings.tsx:92-115`, dos interruptores.
  - App: `features/reservas/settings.tsx:183-227`.
  - Las dos dicen «Recordatorio por WhatsApp 24 horas antes».
- **Pruebas que fijan las 24 h:**
  - `tests/integration/reservas/test_worker_crons.py` (94–206, 434–459) y `test_worker_outbox.py`;
  - `unit/test_reservations_settings.py:74-79`;
  - `unit/test_reservations_templates_catalog.py:22`;
  - el helper `_worker.when()`.

## Decisiones

### D1 — El formato sale de la tabla de países que ya existe, con un ajuste por negocio

`Country` gana `clock: Literal["12h", "24h"] = "24h"`. Pasan a `clock="12h"` los 23 países que CLDR 47 da en 12 h para su idioma principal (leído con el ICU 77.1 de Node, `hourCycle` de `es-XX` y `en-XX`):

`US, CA, MX, GT, SV, HN, NI, CR, PA, CU, DO, PR, CO, VE, EC, PE, BO, CL, AR, UY, PY, GR, CY`

Los 23 ya están en la tabla (`profile.py`); solo cambia su línea. Brasil, España y el resto siguen en 24 h. Añadir o quitar un país es cambiar su línea (1.1).

- **Cómo se sacó (2026-12-03, Node 24.11.1, ICU 77.1, CLDR 47).** Para cada clave de `COUNTRIES` (55), con el idioma principal del país:

  ```bash
  node -e 'const l=new Intl.Locale("es-AR"); console.log(new Intl.DateTimeFormat("es-AR",{hour:"numeric"}).resolvedOptions().hourCycle, l.getHourCycles())'
  ```

  Las dos lecturas (el `hourCycle` del idioma principal y la preferencia de la región, `getHourCycles()`, que sale de `timeData`) coinciden: `h12` en exactamente esos 23 (`es-*` en Hispanoamérica, `en-US`, `en-CA`, `el-GR`, `el-CY`) y `h23` en los otros 32 (`pt-BR`, `es-ES`, `fr-LU`, `en-GB`, `en-IE`…). Muestras: `es-AR` «4:00 p. m.», `es-MX` «4:00 p.m.», `el-GR` «4:00 μ.μ.», `pt-BR` «16:00». Ojo: `en-XX` da `h12` en países europeos que no lo usan (`en-LU`, `en-EE`, `en-HR`…); por eso cuenta el idioma principal, no el inglés.
- **Lista fija en el código, no ICU en marcha.** La tabla se copia una vez de CLDR y queda escrita. Así no cambia el formato de un negocio por actualizar Python, Node o Hermes, y la prueba de T003 fija el conjunto exacto.
- **Ajuste por negocio (1.5, 1.6).** `business_profiles.time_format` (NULL = «Según el país», `'12h'`, `'24h'`), editable en la ficha. `business_clock(country, chosen=None)` devuelve `chosen` si viene; si no, la línea del país; si el país falta o no está, «24h».
- **Idioma.** Un negocio en 12 h dice «p. m.» o «PM» según el idioma del negocio en la plataforma, no según el país (Grecia y Chipre incluidos).

**Alternativas descartadas:** una tabla nueva en la base, que sería una segunda lista de países; y preguntar a ICU en cada llamada, que cambia con la versión (D2).

### D2 — Un solo formateador en Python, en `nexus_api`

Módulo nuevo `apps/api/src/nexus_api/services/business/clock.py`. Contrato en [contracts/clock.md](contracts/clock.md).

- `BusinessClock` (inmutable): `zone_name`, `zone`, `clock`, `language`. `async load_clock(session)` lo arma con `tenants.timezone`, `business_profiles.country` y `business_profiles.time_format` del negocio **del contexto**, sin aceptar un `tenant_id` del llamante. Los crons ya fijan el contexto de cada negocio antes de trabajar (`process_tenant`). Con una zona inválida cae en UTC y deja un log, como `now_note`.
- `time_said`, `range_said`, `day_said`, `when_said`:
  - «3:00 p. m.», «12:00 p. m.» (mediodía), «12:00 a. m.» (medianoche); «3:00 PM» en inglés.
  - Sin cero a la izquierda en 12 h. En 24 h, «15:00», byte a byte como hoy.
  - «a la 1:00 p. m.» con la 1, **solo en 12 h**: es texto nuevo. En 24 h no cambia nada (1.3).
- Espacios normales, porque el texto viaja en variables de plantilla de Meta.
- La API, el worker y el MCP ya importan `nexus_api`; no hace falta paquete nuevo.

**Alternativa descartada:** `babel` o `Intl` de ICU. Cambian con la versión (ICU 72 metió un espacio estrecho antes de «PM»), y el texto tiene que ser el mismo en el prompt, la plantilla y la pantalla.

### D3 — Se guarda y viaja en 24 h; solo cambia lo que se lee

En la base, en la API y en los argumentos de las herramientas, las horas siguen como `HH:MM` de 24 h o como instantes con zona. `hours._fmt` sigue siendo la forma de guardar. Lo que lee una persona o el modelo pasa por `BusinessClock`. El agente sigue llamando `reservas.create(time="15:00")` (3.3).

**Alternativa descartada:** mandar al modelo solo «3:00 p. m.». Obligaría a leer horas de 12 h en cada argumento.

### D4 — Lo que recibe el agente, y cómo llega a los agentes vivos

- **Línea de formato en `now_note`, no en el prompt compilado.** El runtime usa el `system_prompt_rendered` guardado: una línea nueva en `render_facts` solo llegaría al recompilar, y nunca a los agentes en modo «instrucciones». `now_note` se escribe en cada turno y llega a todos a la vez.
  - En 12 h, «jueves 03/12/2026, 3:00 p. m.», más esta frase:

    > Di las horas en formato de 12 horas, como «3:00 p. m.». Entiende cualquier forma («3pm», «3 de la tarde», «15:00»); si no dice mañana o tarde, quédate con la que cae en el horario, y si caben las dos, pregunta.

  - En 24 h, la nota sale byte a byte como hoy: ningún otro cliente cambia (1.3).
  - La nota ya cambia cada minuto, y donde está hoy ya corta la caché (nota de memoria `cache_ratio_low`). La frase de más va dentro del mismo bloque, así que no rompe nada que hoy se aproveche. Moverla de sitio está fuera de alcance.
  - Esto cambia la redacción de 3.2 en la spec («recibir en cada turno», no «prompt compilado»).
- **AgentBundle.** Gana `clock`, cargado junto a `timezone` en `agent_loader.py` con el formato **efectivo**: `business_clock(country, chosen=time_format)`, no solo el país. Si no, el ajuste de la ficha no llegaría al agente.
- **Horario del prompt.** `phrase`, `shifts_text` y las fechas especiales (`compilation.py`) reciben el `BusinessClock`. En 24 h dan los mismos bytes, y `test_48` no cambia. En 12 h el texto nuevo llega al recompilar: lo hace un paso de despliegue (D13) con `recompile_active_versions`, que reescribe la versión activa en su sitio, sin versión nueva, sin pasada de pruebas y avisando al worker.
- **«Abierto o cerrado ahora».** `agent_console_policy.py` usa el mismo `BusinessClock`; sin horario en la ficha, la zona del negocio (7.2).
- **Ambigüedad «a las 3» (2.3).** La frase de arriba más los casos de evaluación. No hay analizador en el runtime: el modelo ya entiende «3pm» en todas las conversaciones de Jemma.
- **Compañero de consola** (`console_context._clock`, `turn_environment`). Habla con una persona del partner, en su zona, y la persona no tiene país. Queda en 24 h; fuera de alcance, apuntado en la spec.

### D5 — Herramientas: hora local, el texto que se dice y nada de UTC

Contrato en [contracts/tool-outputs.md](contracts/tool-outputs.md).

| Herramienta | Hoy | Pasa a |
|---|---|---|
| `reservas.*` (`BookingBrief`) | `start`/`end` locales + `starts_at` UTC | `start`/`end` + `start_said`/`end_said`; sin `starts_at` |
| `reservas.find_slots` | HH:MM | igual + `said` por hueco y `first_fit_said` |
| `client.get_history` | `starts_at` UTC | `date`, `start`, `start_said` locales; sin `starts_at` |
| `notification.schedule_reminder` | `run_at` sin desfase = UTC | en la zona del negocio (3.4); salida `run_at` local con desfase + `run_at_said` |
| `booking.*` | `starts_at`/`ends_at` UTC; días en UTC | locales con desfase + `start_said`; días en la zona (3.5) |
| `commission.*` | días en UTC | días en la zona (3.5) |
| notas de herramientas (`pipeline.py`) | «HH:MM UTC» | hora del negocio en su formato |

- **`*_said` solo aparece si difiere del HH:MM.** Un negocio en 24 h recibe lo mismo que hoy, sin tokens de más.
- **Simulación de la evaluación.** `world.py` y `registry.py` siguen el contrato: guardan su UTC por dentro, pero devuelven al modelo lo mismo que el servidor real.
- **Barrido nuevo.** `apps/mcp/tests/test_091_no_utc_instants.py` recorre el registro MCP: ningún modelo de salida lleva un `datetime`, salvo un inventario cerrado con techo 5 (`run_at` y los `starts_at`/`ends_at` de `booking.*`), cada uno comprobado con el desfase del negocio. Así falla el día que alguien devuelva un instante UTC al modelo.
- **Alternativa descartada:** dejar `starts_at` y pedir en el prompt que no lo use. Es lo que hoy hace el prompt de Jemma, y no basta.

### D6 — La revisión del constructor marca un formato que contradice el del negocio (3.6)

`incoherences()` (`agent_spec/compiler.py`), cuando hay ficha, busca instrucciones de formato explícitas:
- «formato de 12/24 horas», «formato 24h», «reloj de 24 horas», «usa a. m./p. m.».

Si el número no es el del negocio, añade:

`Incoherence("contradicts_business", pointer, "formato de hora «…»; en este negocio, «3:00 p. m.»")`

`Facts` gana `clock`, el efectivo (país y `time_format`). No marca cada «16:00» suelto: eso ya lo mira `_hours_said`. El prompt v35 de Jemma («Utiliza el formato de 24 horas.») es el caso de prueba.

### D7 — La API manda `clock` al lado de la zona; el front nunca mira el país

Allí donde la API ya da la zona de un negocio, da además `clock` («12h» o «24h»), siempre el efectivo (país y `time_format`, con `business_clock(country, chosen=time_format)`). Así la regla vive solo en D1 (1.4). Lista en [contracts/api-fields.md](contracts/api-fields.md):
- `LiteBusinessOut` (consola lite y app);
- `SettingsOut` de Reservas;
- el detalle y las filas de cliente de la consola del partner;
- `Basics` de la ficha, que además añade `clock_example` (1.5);
- la página de programaciones, la sesión del Playground y el informe;
- `Tenant` del panel.

`tenants.timezone` es `NOT NULL` (por defecto «UTC»), así que la API siempre tiene una zona y el tipo de `timezone` no cambia; la app 1.3.1 ya publicada lo consume. «No la sabe» (6.5) es cosa del front: una pantalla que no recibe zona de su respuesta, o la recibe vacía, lo dice en vez de suponer una. La app deja de caer en «America/Santiago» y lee `LiteMe.business.timezone`.

### D8 — Días y meses en la zona de cada negocio (6.1)

- **En SQL**: `date_trunc('day', timezone(:zone, created_at))` con la zona del negocio, en vez de `timezone('UTC', …)`. **En Python**: `now.astimezone(zone).date()`. Los límites de mes o semana se calculan en la zona y se pasan a UTC para filtrar.
- **Agregados de partner** (su Inicio, su consumo): cada fila se cuenta en la zona de **su** negocio. `tenant_snapshots` ya hace una consulta por negocio; recibe la zona de cada uno. Así el Inicio de Autprod cuenta las conversaciones de las 9 p. m. de Jemma en su día (CE-004).
- **Solo las listas del panel de admin que mezclan negocios** se quedan en UTC, rotuladas (aclaración 4).
- **Sitios:**
  - `console_home.py`, `lite/usage.py` y `lite_home.py` (ritmo del saldo);
  - `partner_panel.py` (mes) y `improvement/suggestions.py` (lunes);
  - en el front, `usage-v2.tsx` (mes UTC) y `agent-improvements.tsx:322`, que pinta una fecha sin hora como medianoche UTC.
- **El presupuesto de pruebas** (`api/console/playground.py`, `PlaygroundBudgetOut`) es del partner y suma todos sus clientes, así que no tiene zona de negocio. Se queda en el mes UTC. `budget-bar.tsx:48,62` lo pinta en UTC con rótulo, en vez de convertirlo a la zona del navegador (hoy sale «31 de agosto» al oeste de UTC).

**Alternativa descartada:** cortar en la zona del navegador. La dueña en Caracas y su partner en Madrid tienen que ver lo mismo (escenario 3.2).

### D9 — Una sola escritura de la zona y del país (7.1, 7.3)

`set_business_zone(session, tenant_id, zone, *, actor)` en `services/business/profile_edits.py`, en una sola operación:
1. escribe `tenants.timezone` y `business_profiles.timezone`;
2. llama a `recompile_active_versions`;
3. publica `PROMOTE_CHANNEL` al confirmar, para que el worker suelte `timezone` y `clock` del `AgentBundle`.

- La llaman `update_basics`, `api/admin/tenants.py` y el alta de cliente de la consola.
- **Un cambio de país o de formato elegido** pasa por el mismo final (pasos 2 y 3), porque cambia el formato (1.7). `set_business_clock(session, tenant_id, chosen, *, actor)`, en el mismo módulo, escribe `business_profiles.time_format` y sigue los pasos 2 y 3; la llama `update_basics`. Ese final (recompilar y publicar) es una función propia, `_recompile_and_announce`, que llega con US1 (T076): `update_basics` la llama también cuando cambia el país, así que 1.7 queda cubierto sin esperar a US4. `set_business_zone` (T063) la reutiliza.
- **Prueba (7.3).** `apps/api/tests/unit/test_091_zone_single_writer.py` barre con `ast` `apps/*/src`: toda asignación a `.timezone` de un `Tenant` o un `BusinessProfile` fuera de `set_business_zone` falla, salvo un inventario cerrado de altas.

### D10 — Los correos con hora de un negocio

`client_invitation_email.py` pasa a `expires_at.astimezone(zone).date()` con la zona del negocio invitado (6.6). El correo de contraseña no cambia.

### D11 — Los recordatorios: dos avisos con hora, mismo cron, misma cola

Modelo en [data-model.md](data-model.md); contrato de ajustes en [contracts/reservas-settings.md](contracts/reservas-settings.md).

- **Ajustes.** `ReservationSettings` gana seis columnas:
  - `first_notice_enabled` y `first_notice_hours` (12–72, por defecto 24);
  - `second_notice_enabled` y `second_notice_hours` (2–12, por defecto 6);
  - `quiet_from_hour` (18–23, por defecto 21) y `quiet_until_hour` (5–11, por defecto 8): la **franja sin avisos**, en horas en punto del negocio;
  - CHECK de márgenes y `second < first`.

  La franja es de Servicios y no se apaga (Luis). Con esos márgenes siempre cruza la medianoche, así que «dentro de la franja» es `hora >= quiet_from or hora < quiet_until`, sin caso especial.

  `confirm_enabled` y `reminder_enabled` se quedan y deciden **qué** dice un aviso, como hoy, según `automatic_kind`. Los avisos nuevos deciden **cuándo**. Así un cliente con «recordatorio» apagado y «pedir confirmación» encendido sigue sin avisar a las confirmadas (5.11). La spec 5.2 se precisa en ese sentido. `confirm_when` sigue siendo solo de Aforo.
- **Cuándo sale cada aviso** (función pura `notice_plan(res, settings, clock, now)`, probada con reloj fijo):
  1. `due = starts_at - N h` (horas reales: con cambio de hora cuenta el tiempo transcurrido).
  2. Si la reserva se creó **o se movió** después de `due`, ese aviso no sale: `booked_after` (5.4). El momento de moverla es el del último evento `moved`, que ya existe, con índice por reserva.
  3. Si `due` cae dentro de la franja sin avisos del negocio, `send_at` pasa al final de la franja siguiente (`quiet_until_hour`, 5.6); si no, `send_at = due`.
  4. Si a la cita le falta menos de 1 h en `send_at`, no sale: `under_one_hour` (5.5), o `night` si fue por el paso 3.
  5. Si el primero, movido al final de la franja, queda después del segundo o a menos de 2 h de él, y el segundo va a salir, el primero no sale: `next_to_second` (5.7).
  6. Si el equipo pidió confirmación a mano desde 2 h antes de `send_at` **o después**, no sale: `asked_by_hand` (5.8). Se lee del evento `confirmation_requested` con `actor_kind` de persona.
  7. **Momento real del envío.** Con `now` ≥ `send_at`, el aviso ya no sale, con `late` (5.14), si se cumple una de estas dos cosas:
     - `now > send_at + 15 min`;
     - en Servicios, `now` cae dentro de la franja sin avisos del negocio.

     Las dos dicen lo mismo: `send_at` nunca cae dentro de la franja (paso 3), así que un aviso que llega a ella sin salir solo podría salir a su final, con horas de retraso. No se espera: se decide ya.

     **Dónde se mira:** en los dos sitios, con la misma función `on_time(send_at, now, clock, settings)` (la franja y el modo salen de `settings`).
     - Al encolar (`request_confirmations`): la decisión queda como fila `skipped`.
     - En el remitente, antes de cada intento, también de los reintentos: la fila `pending` pasa a `skipped` / `late`, con `notice_skipped`.
     - Para eso la fila guarda `send_at` (columna nueva, [data-model.md](data-model.md) §2). Sin el remitente, una cola atascada o un reintento mandarían un aviso dentro de la franja (5.6).

     **Por qué 15 minutos** (cadencia de hoy, leída en el worker):
     - `reservations-cron` (`request_confirmations`) pasa cada 60 s (`DEFAULT_TICK_SECONDS = 60`);
     - `reservation-outbox-cron` pasa cada 10 s (`DEFAULT_TICK_SECONDS = 10`);
     - un error se reintenta a 1 y a 5 min, y al tercero queda `failed`.

     En marcha normal un aviso sale a ~70 s de `send_at`, y con los dos reintentos a ~7 min. 15 min deja el doble de margen y corta una cola parada.

     **Un reintento que llega pasados los 15 min** termina `late`, no `failed`: el historial dice que llegó tarde y `last_error` guarda el error.

     **Una franja que cambia mientras un aviso espera.** El cron decide cuando `now ≥ send_at`, recalculando `send_at` con la franja vigente en cada pasada. Si a las 7:00 el cliente adelanta el final de la franja de las 8:00 a las 6:00, un aviso que esperaba a las 8:00 pasa a tener `send_at` 6:00, ya más de 15 min atrás: queda `late` y no sale. Es la misma regla que al encender un aviso o subir sus horas (5.14): un cambio de ajustes no dispara mensajes atrasados. Si el cliente alarga la franja para que tape un `send_at`, el aviso se mueve al nuevo final. Ningún aviso sale dentro de la franja vigente.

     Es lo que impide que encender el segundo aviso, subir el primero de 24 a 72 h o un cron parado manden de golpe los avisos cuya hora ya pasó, y que uno que llega tarde salga dentro de la franja (5.6, CE-003).

  El «o después» del paso 6 cubre lo que hoy hace `confirmation_requested_at >= due`, y evita que un aviso salga tarde tras una petición manual. La spec 5.8 se precisa así. **Alternativa descartada para 5.14:** comparar con `reservation_settings.updated_at`. Cambia con cualquier ajuste (la lista de espera, por ejemplo) y saltaría avisos que nadie tocó.
- **El cron.** Ni nuevo ni con nombre nuevo: `request_confirmations` pasa a mirar las reservas con `now < starts_at <= now + first_notice_hours` y aplica `notice_plan` a cada aviso. No cambia el contrato de nombres del worker.
- **Una vez por reserva, por aviso y por hora.** La clave es `notice{n}:{reservation_id}:{epoch(starts_at)}`. La fila de la cola gana `notice` (1 o 2), `for_starts_at` y `send_at` (paso 7).
  - Si la reserva se mueve, la hora nueva tiene sus propias claves (5.9).
  - `_still_applies` descarta como `stale` una fila cuyo `for_starts_at` ya no es la hora de la reserva. Así no sale el aviso de la hora vieja con el texto de la nueva.
- **Lo que ya salió cuenta como primer aviso (5.12).** Una fila `ask:{id}:auto` o `reminder:{id}`, en cualquier estado, equivale a «primer aviso hecho» para esa reserva. La migración no inserta ni cambia filas; el despliegue no envía nada.
  - **Límite aceptado:** una reserva que ya tenía aviso y se mueve después del despliegue no recibe un primer aviso nuevo, pero sí el segundo si está encendido.
- **Decisiones que no salen enviadas.** Se escriben en la cola como fila `skipped` con su motivo, y eso da la vez única.
  - Una fila así nunca se manda: el remitente solo toma `pending`.
  - Historial (5.10): un evento nuevo, `notice_skipped {notice, why}`.
  - Logs: `reservas.notice.skipped` con `tenant_id`, `reservation_id`, `notice` y `why`.
  - `reminder_sent`, `notified` y `confirmation_requested` automáticos ganan `data.notice`, y la consola dice «Primer aviso» o «Segundo aviso».
- **Texto.** Se sigue escribiendo al enviar (`compose`). `when_text` pasa a `clock.when_said(starts_at, now=ahora)`: «hoy a las 4:00 p. m.» se calcula con el día del envío (4.2).
- **Plantillas.** Los cuerpos aprobados no cambian (4.3); `{{cuando}}` admite las tres formas. `_EXAMPLES` toma el formato del negocio que crea la plantilla (4.4). Una plantilla que un partner editó con la 075 conserva sus variables; si su frase no casa con «hoy…», es texto del partner, y el editor muestra el ejemplo nuevo.
- **Aforo.**
  - No cambia salvo el paso 6, la petición a mano (5.8, 5.13). Es el mismo `notice_plan` con un solo aviso.
  - La franja no aplica a Aforo: un restaurante avisa 3 h antes de una cena a las 23:00. CE-003 se precisa como «en Servicios». Las dos columnas existen en todas las filas, pero Aforo no las lee ni las muestra.
- **Clientes que ya existen (5.11).** La migración pone `first_notice_enabled=true`, `first_notice_hours=24`, `second_notice_enabled=false` y la franja de 21 a 8. La franja y el «menos de 1 h» les aplican también.
  - **Cambio de comportamiento aceptado:** una cita a las 7:00 a. m. recibía su aviso de 24 h a las 7:00 del día anterior y ahora lo recibe a las 8:00, al final de la franja por defecto. Es la regla de CE-003; con 24 h, el «menos de 1 h» no puede ocurrir.
- **Nuevos.** `apply_defaults` pone `second_notice_enabled=true` al activar Reservas.

### D12 — El formateador del front: uno en `@nexus/ui`, copiado por generador a la app

- **`packages/ui/src/lib/clock.ts`** es el espejo escrito a mano de D2:
  - `timeSaid`, `rangeSaid`, `daySaid` y `whenSaid`;
  - `wallTime(at, timeZone)` → horas y minutos locales, con `Intl.DateTimeFormat#formatToParts` y `hourCycle: "h23"`, que solo da números;
  - `parseTimeSaid(text)` → «HH:MM» o `null`.

  Las palabras las pone el código propio, no ICU.
- **Lo usan** la consola (raíz) y el panel, que ya depende de `@nexus/ui`.
- **La app** no depende de `@nexus/ui`, pero ya copia `tokens.css` con `pnpm gen`. Un `scripts/gen-clock.mts` copia `clock.ts` a `apps/mobile/src/lib/clock.gen.ts`, y `gen:check` falla si difieren. Es el mismo código, no una segunda regla.
- **Vectores compartidos.** `packages/ui/src/lib/clock-vectors.json` lleva los casos del contrato: mediodía, medianoche, «a la 1», inglés, 24 h y cierre a las 24:00. Los comprueban pytest, vitest y la app, y así una deriva entre Python y TS sale en rojo.
- **`formatDateTime` y familia** ganan `timeZone` y `clock` obligatorios donde el dato es de un negocio. Lo de cuenta o sistema (caducidades de enlaces, versiones, salud) sigue como hoy.
- **Pantallas que cambian** (6.2): las listas exactas van en tasks.md.
  - Consola: Bandeja (`inbox-model.ts` y sus 4 sitios), la página lite de la Bandeja (pasa la zona a `<InboxView>`), rendimiento del agente, auditoría del cliente, Reservas (`dates.ts`), programaciones, Playground y métricas.
  - App: Bandeja, conversación y contacto, lista de espera (`waitlist.tsx:208-215`) y Reservas.
  - Panel: conversaciones y mensajes de un negocio, y bajas del canal. Sus listas que mezclan negocios, en UTC con rótulo.
- **Horas escritas a mano (2.2).** Un `TimeField` en `@nexus/ui` sustituye a los cuatro `<input type="time">`: acepta «3pm», «3 de la tarde», «15:00» y «3:00 p. m.», y al salir muestra el formato del negocio. En 12 h pregunta «¿mañana o tarde?» ante una hora sin a. m./p. m. (también «3:00»), y el cierre de un turno acepta «24:00» con `allowEndOfDay` ([contracts/clock.md](contracts/clock.md)). Los desplegables de `timeOptions` muestran sus etiquetas con `timeSaid`.
- **Zona distinta de la del navegador (6.3).** Un rótulo «Hora de Caracas» junto a la hora o en la cabecera de la lista.
- **Pintado en el servidor (6.4).** Con la zona explícita, servidor y navegador dan los mismos bytes. Una prueba de render en servidor con `TZ=UTC` lo fija.

**Alternativa descartada:** `Intl` con `hour12`. Tiene la misma deriva de ICU que D2, y Hermes (la app) no siempre trae los mismos datos.

### D13 — Despliegue y entrega

- **Orden:** migración → API, worker y MCP → recompilar → consola y panel → app.
  1. La migración añade columnas con valores por defecto y amplía los CHECK. Toma el siguiente número libre al fusionar: la 0248 la tiene el worktree de la 088.
  2. API, worker y MCP salen juntos, porque el contrato de herramientas cambia a la vez para todo agente.
  3. Paso de despliegue único, `scripts/recompile_12h.py`: `recompile_active_versions` para los negocios cuyo formato pasa a «12h» (los 23 países de D1, sin `time_format` elegido). Sin versión nueva y sin cobro.
     - **No es solo Jemma.** Todo negocio en esos países cambia de formato al desplegar (decisión de Luis). Antes de fusionar a `main`, `--dry-run` contra prod lista los negocios y sus partners, y marca los agentes cuyas instrucciones piden otro formato (la misma regla de D6: «formato de 24 horas», «formato 24h»…). Si no, el despliegue repetiría en cada negocio que cambia la contradicción de la v35 de Jemma. Luis avisa a esos partners, con los agentes marcados (T078). Un partner que prefiera 24 h lo elige en la ficha en cuanto sale, y ese cambio recompila como cualquier otro (1.7).
  4. Consola y panel, en el mismo despliegue.
  5. La app va **por tiendas**, no OTA: trae ajustes nuevos y un dato nuevo (`clock`), y la D19 de la 031 manda eso a revisión. Hasta que salga, la app sigue en 24 h y con dos interruptores; los avisos funcionan porque los decide el servidor.
- **Esquemas y generación.** `export_openapi.py`, `pnpm gen` y `verify.sh mobile`, en la misma tarea que añade `clock` (memoria: un esquema nuevo rompe `test-mobile`).
