---

description: "Tareas de la spec 100: el calendario del centro, y los calendarios dentro de Reservas"
---

# Tareas: el calendario del centro, y los calendarios dentro de Reservas

**Entrada**: `specs/100-calendario-del-centro/`: spec, plan, research, data-model, contracts y quickstart.

**Pruebas**: obligatorias (constitución §VII). Cada bloque de pruebas se escribe y se ve en rojo antes de implementar.

**Organización**: por historia de la spec.
- **H1:** el bloque de calendarios pasa a Reservas. Solo consola, se entrega sola y primero.
- **H2:** el calendario del centro en servicios.
- **H3:** el calendario del centro en aforo.

## Reglas de este repo *(constitución)*

- Cada tarea cita sus requisitos (`_Requisitos: N.m_`).
- Cada tarea entregada se anota: `Entregado: PR #NNN (rama), fusionado YYYY-MM-DD`.
- **Test primero:** se escribe, se ve en rojo, y solo entonces se implementa. Un test que hace `skip` no cubre nada.
- **Aislamiento:** la garantía 1 tiene cinco tareas en `tests/isolation/test_center_calendar_isolation.py` (T008 a T012), más el barrido de `test_console_scope.py`. Una prueba en rojo bloquea el merge.
- **Base propia para pytest:** `NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_100`, con su propio Redis. Nunca la base compartida `nexus`, y nunca dos suites a la vez sobre la misma base.
- **Worker:** con `uv run --with lupa`. Sin lupa, `test_consumer_coalesce` da rojos falsos.
- **Acciones del navegador:** toda llamada va por `settleAction`.
- **Textos:** en español y en inglés, sin punto y coma (`words.test.ts`).

**Rutas:**
- API: `apps/api/src/nexus_api/` y `apps/api/tests/`;
- consola: `apps/console/src/`;
- app móvil: `apps/mobile/`, solo su esquema generado.

---

## Fase 1: Preparación

- [x] T001 Dejar el entorno listo en el worktree:
  - `cd apps/api && uv sync --extra dev`;
  - `pnpm install --frozen-lockfile` en la raíz;
  - la base `nexus_test_100`, migrada hasta `0251_calendar_signup_links`.

  Antes de tocar nada, comprobar que pasan:
  - `tests/integration/reservas/test_calendario_por_profesional.py`;
  - `test_calendar_sync.py`;
  - `test_097_calendar_link.py`;
  - `test_097_calendar_link_public.py`;
  - `pnpm --filter @nexus/console test -- reservas`.

  _Requisitos: 11.3_

---

## Fase 2: Historia 1 — Los calendarios, dentro de Reservas (P1) 🎯 se entrega sola

**Objetivo**: en Negocio, el bloque «Calendarios de Google» sale de Equipo y queda al final de Reservas, con las mismas filas y acciones.

**Prueba independiente**: con un cliente en servicios, Reservas termina con los calendarios y Equipo no los tiene. Sin equipo, el bloque lleva a Equipo. El analista lo ve sin botones.

**Nota**: hasta H2 no hay fila del centro. En H1, el bloque solo sale en modo servicios, como hoy. 1.2 y 1.5 se completan en T040 y T041.

### Pruebas (rojo primero)

- [x] T002 [US1] En `apps/console/src/components/business/sections/__tests__/reservas-sections.test.tsx`, mover a «Negocio › Reservas» los casos de calendario de «Negocio › Equipo» (hoy en las líneas ~203 y ~219):
  - Reservas termina con «Calendarios de Google», con una fila por profesional, sin «Ir a Google» ni «Elegir calendario»;
  - «Enviar enlace», «Anular» y «Desconectar» van por las acciones del partner;
  - Equipo ya no enseña filas de calendario.

  _Requisitos: 1.1, 1.2_
- [x] T003 [US1] Mismo archivo:
  - servicios sin equipo: el bloque dice que primero hay que añadir a alguien y lleva a Equipo;
  - solo lectura: el analista ve el bloque sin controles;
  - parcial: sin el equipo leído, el bloque dice que no cargó y deja reintentar;
  - aforo: no hay bloque (hasta H2).

  _Requisitos: 1.3, 1.4_

### Implementación

- [x] T004 [US1] En `apps/console/src/components/business/sections/team-section.tsx`, quitar `StaffCalendarsSection` y las acciones de calendario del partner. El comentario de cabecera dice dónde están ahora.
  _Requisitos: 1.1_
- [x] T005 [US1] En `apps/console/src/components/business/sections/reservas-business-section.tsx`, montar al final del modo servicios un bloque «Calendarios de Google» con `StaffCalendarsSection`:
  - con las cuatro acciones del partner que hoy inyecta Equipo: enviar enlace, anular, desconectar y comprobar;
  - con el estado vacío que lleva a Equipo y el parcial con reintento;
  - el analista, sin controles.

  Ajustar `business-sections.tsx` si el refresco del equipo dependía de Equipo.
  _Requisitos: 1.1, 1.2, 1.3, 1.4_
- [x] T006 [P] [US1] Añadir los textos del bloque, del vacío y del parcial en `apps/console/src/i18n/lanes/reservas.ts`, en español y en inglés.
  _Requisitos: 1.3_
- [x] T007 [US1] Enmendar la ubicación en `specs/097-reservas-del-partner/spec.md` (historia 3 y donde diga Equipo) y en `docs/console.md`: los calendarios están en Reservas.
  _Requisitos: 11.2, 11.3_

**Checkpoint H1**:
- `pnpm --filter @nexus/console test` en verde;
- `next build` de la consola;
- las cuatro puertas de UI sobre el bloque movido (T050).

Se puede abrir un PR solo con H1 si Luis quiere verlo antes en staging.

---

## Fase 3: Base del centro (bloquea H2 y H3)

### Aislamiento (garantía 1, rojo primero)

- [x] T008 [P] Prueba de aislamiento en `apps/api/tests/isolation/test_center_calendar_isolation.py`. Con `app.tenant_id` de un cliente, `reservation_center_calendar` y `reservation_center_events` de otro:
  - no se leen;
  - no se cambian;
  - no se insertan (RLS `FORCE` con `WITH CHECK`).

  _Requisitos: 10.2_
- [x] T009 [P] Mismo archivo: una fila de `reservation_center_events` con el `tenant_id` de A y el `reservation_id` de una reserva de B la rechaza la clave ajena compuesta `(tenant_id, reservation_id)`.
  _Requisitos: 10.2_
- [x] T010 [P] Mismo archivo, enlaces:
  - el token del enlace del centro de A, usado en las rutas `/console/channel-signup/{token}/calendar/*` con datos de B, no lee ni cambia nada de B;
  - las rutas del partner `…/clients/{ref de B}/reservas/center-calendar*` con la sesión de un partner que no tiene a B dan el mismo 404 que un `ref` inventado.

  _Requisitos: 10.1_
- [x] T011 [P] Mismo archivo: una pasada del centro de A, con el doble de la puerta, solo escribe, reescribe y borra eventos de reservas de A, aunque B tenga reservas vivas en la misma ventana.
  _Requisitos: 10.3_
- [x] T012 [P] Mismo archivo: con un enlace del centro usado, anulado o caducado, `POST /{token}/calendar/start` no llama a `gateway.link` ni crea una fila.
  _Requisitos: 10.4_

### Base de datos

- [x] T013 Prueba de migración en `apps/api/tests/integration/reservas/test_100_center_migration.py`. Sube y baja `0252_center_calendar`, y comprueba:
  - las dos tablas con RLS `FORCE`;
  - un enlace `calendar_center` con `staff_id` o `agent_id` lo rechaza `ck_channel_signup_links_center`;
  - un segundo enlace vivo del centro del mismo cliente lo rechaza `uq_channel_signup_links_one_live_center`;
  - `ck_channel_signup_links_calendar_staff` sigue igual;
  - el disparador: el mismo `calendar_id` en el centro y en un profesional del mismo cliente da `IntegrityError` en los dos órdenes, y no da error si la otra fila está en `disconnecting`.

  _Requisitos: 6.1, 4.2_
- [x] T014 Escribir `apps/api/alembic/versions/0252_center_calendar.py` sobre `0251`, siguiendo `data-model.md`:
  - **`reservation_center_calendar`:** clave `tenant_id` con clave ajena a `tenants ON DELETE CASCADE`. Columnas `varchar(255)` como en 0174/0228. `connection_status varchar(16)` con CHECK `IN ('pending','connected','needs_reauth','disconnecting')`. `last_error varchar(200)`.
  - **`reservation_center_events`:** clave `(tenant_id, reservation_id)` con clave ajena compuesta a `reservations (tenant_id, id) ON DELETE CASCADE`, y `fingerprint char(32)`.
  - **RLS:** `ENABLE` y `FORCE`; la política `<tabla>_tenant_isolation` con `USING` y `WITH CHECK` sobre `NULLIF(current_setting('app.tenant_id', true), '')::uuid`; `GRANT … TO nexus_app`.
  - **Exclusividad:** la función `reservation_calendar_owner_check()`, con `pg_advisory_xact_lock(hashtextextended(tenant||'|'||calendar,0))` y `unique_violation` con la restricción `uq_reservation_calendar_owner`. Disparadores `BEFORE INSERT` y `BEFORE UPDATE OF calendar_id WHEN (NEW.calendar_id IS DISTINCT FROM OLD.calendar_id AND NEW.calendar_id IS NOT NULL)` en las dos tablas.
  - **El enlace:** los tres CHECK ampliados y el índice parcial del enlace.
  - **Auditoría:** las seis acciones del vocabulario, con su texto en español y en inglés.
  - **La bajada**, en orden inverso.

  _Requisitos: 6.1, 4.1, 4.2, 9.4, 10.2_
- [x] T015 En `apps/api/src/nexus_api/services/channel_signup_links.py`:
  - `CALENDAR_CENTER = "calendar_center"`;
  - `mint_center_link()` anula el enlace vivo anterior del cliente con su auditoría (7 días, un uso, solo la huella), y `live_center_links()`;
  - `revoke_link()` audita `reservations.center_calendar_link_revoked` para este canal.

  `CHANNELS` no cambia, así que `mint_link` sigue diciendo `unknown_channel` y Canales no lo lista. Pruebas en `apps/api/tests/integration/reservas/test_100_center_link.py`, en rojo primero.
  _Requisitos: 4.1, 4.2, 9.4_

**Checkpoint**: T008 a T013 se ven en rojo; tras T014 y T015, T008, T009 y T013 en verde. T010 a T012 se ponen en verde en H2.

---

## Fase 4: Historia 2 — Todas las citas del negocio en un calendario (P2)

**Objetivo**: el partner manda un enlace, el dueño elige un calendario, y todas las reservas vivas de los próximos 60 días salen ahí con servicio, cliente y profesional. Se mantienen al día y no bloquean nada.

**Prueba independiente**: quickstart, «En local» y «En la consola», pasos 1 a 7, en modo servicios.

### Pruebas (rojo primero)

- [x] T016 [P] [US2] En `apps/api/tests/unit/test_reservations_center_title.py`, `center_title()`:
  - con cliente y sin cliente;
  - pendiente («Por confirmar · »);
  - el nombre del contacto cuando falta `contact_name`;
  - la huella cambia si cambia el título, la hora o el calendario, y no cambia si no.

  _Requisitos: 2.2, 2.4, 3.1, 3.7_
- [x] T017 [P] [US2] En `apps/api/tests/integration/reservas/test_calendario_del_centro.py` (nuevo), con el doble de `_calendars.py` ampliado para recordar título, zona y descripción. Tres reservas de dos profesionales salen en el centro:
  - con su título;
  - en la zona del negocio;
  - con `send_updates: none` y sin asistentes;
  - con la descripción solo `auphere:centro:<id>`.

  Los calendarios de los profesionales siguen con «Ocupado».
  _Requisitos: 2.1, 2.2, 2.5, 2.6, 2.7, 2.8_
- [x] T018 [P] [US2] Mismo archivo, al día:
  - cambiar de profesional, de servicio, de nombre o confirmar deja un solo evento con el título nuevo;
  - mover la hora deja un solo evento a la hora nueva;
  - cancelar o marcar no presentada lo borra;
  - un evento borrado o movido a mano vuelve;
  - un título cambiado a mano no se toca.

  _Requisitos: 3.1, 3.2, 3.3, 3.4, 3.7_
- [x] T019 [P] [US2] Mismo archivo, lo ajeno:
  - un evento sin marca en el calendario del centro no cambia los huecos (`find_slots`) ni crea `reservation_busy`;
  - un evento con marca del centro de una reserva viva sin referencia se adopta; de una reserva cancelada o inexistente, se borra;
  - un evento con marca del centro en el calendario de un profesional, o en el «Google del negocio» antiguo, no cuenta como ocupado ni lo toca `_settle_marked`;
  - con la conexión antigua (`tenant_<slug>`) activa y sobre la misma cuenta, el centro no escribe con ella: sin fila del centro no se escribe nada, y la conexión antigua solo se lee.

  _Requisitos: 3.5, 3.6, 8.1, 8.2_
- [x] T020 [P] [US2] Mismo archivo, la pasada:
  - un fallo del centro (permiso, escritura) queda en su fila y los profesionales se sincronizan igual;
  - con una puerta lenta, el centro corta en `CENTER_BUDGET` y la pasada termina, con el ocupado de los profesionales guardado;
  - como mucho 100 escrituras por pasada;
  - `reservation_center_events` y `reservations` se escriben solo en `_own_tx`: con una reserva bloqueada `FOR UPDATE` en otra conexión, la pasada no espera más de `LOCK_TIMEOUT`.

  _Requisitos: 3.8_
- [x] T021 [P] [US2] En `test_100_center_link.py`, el partner:
  - `POST /center-calendar/link` da 201 una vez y anula el anterior;
  - 409 `calendar_already_connected`, `calendar_disconnecting` y `calendar_unavailable`;
  - `DELETE …/link` da 204;
  - `DELETE /center-calendar` da 204, y 404 si no hay;
  - `POST …/refresh` da 200 con freno de 5 s;
  - el analista recibe 403 en todas;
  - `calendar_name` va nulo y no sale ningún dato de clientes.

  _Requisitos: 4.1, 4.2, 4.3, 4.4, 4.7, 9.2, 9.3_
- [x] T022 [P] [US2] Mismo archivo, la página:
  - `GET /{token}` con `channel: "calendar_center"` y el nombre del negocio;
  - `start` usa la identidad `tenant_<slug>_center`;
  - `refresh` da `needs_calendar` aunque el principal se pueda escribir, y `used_by` en los calendarios de los profesionales;
  - `PUT` deja el enlace usado y audita `…_link_used` (con la cuenta) y `…_chosen`;
  - 409 `calendar_in_use` con `used_by`, 422 `unknown_calendar`, 409 `calendar_not_started_here`;
  - usado, anulado o caducado: su estado, sin datos del negocio;
  - el límite de intentos.

  _Requisitos: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 4.6, 6.1, 6.2_
- [x] T023 [P] [US2] Mismo archivo, la lite:
  - `connect` devuelve la dirección de Google, y 422 `use_calendar_link` con `share`;
  - `link`;
  - `calendars` con `used_by`;
  - `PUT` con calendario: cambiarlo mueve los eventos por venir;
  - `PUT null` desconecta;
  - 409 y 422 como arriba;
  - el partner recibe 403.

  `SettingsOut.center_calendar` sale en la lite (con `calendar_name`) y en la del partner (sin él).
  _Requisitos: 4.5, 6.2, 6.5, 9.1, 10.5_
- [x] T024 [P] [US2] En `test_calendario_por_profesional.py`:
  - si el principal de un profesional es el calendario del centro, no se le asigna y su fila pide elegir;
  - elegir para un profesional el del centro da 409 `calendar_in_use` con `used_by: "center"`, en la lite y en la página del enlace.

  _Requisitos: 6.1, 6.3_
- [x] T025 [P] [US2] En `test_calendario_del_centro.py`, el ciclo de vida:
  - desconectar deja de escribir al momento, y la pasada siguiente borra los eventos por venir, revoca y deja los pasados;
  - con permiso perdido revoca igual y no reintenta;
  - permiso perdido pasa la fila a `needs_reauth` y reconectar conserva el calendario;
  - un calendario que ya no existe da `calendar_gone`;
  - borrar el cliente revoca la conexión del centro y su conexión anterior;
  - apagar el módulo no para el centro.

  _Requisitos: 7.1, 7.4, 7.5, 7.6, 7.7_
- [x] T026 [P] [US2] Mismo archivo, auditoría: pedir, anular, usar, conectar, elegir y desconectar dejan su fila con el actor (`console:`, `client:` o `link:`), y ninguna lleva `connection_id` ni `tenant_<slug>_center`.
  _Requisitos: 9.4_
- [x] T027 [P] [US2] Pruebas de consola:
  - `apps/console/src/components/reservas/settings/__tests__/center-calendar.test.tsx`: los siete estados, «Copiar de nuevo», «Anular», el diálogo de «Desconectar» con la cuenta, el analista sin controles y el cliente con el nombre del calendario;
  - `reservas-sections.test.tsx`: el centro es la primera fila del bloque;
  - `apps/console/src/app/connect/calendar/__tests__/`: la variante del centro, sin ninguno marcado de antemano, con el aviso y los calendarios de los profesionales deshabilitados con su nombre.

  _Requisitos: 1.2, 4.3, 5.1, 5.3, 7.2, 9.1, 9.2_

### Implementación

- [x] T028 [US2] En `apps/api/src/nexus_api/services/reservations/calendar_sync.py`:
  - `CENTER_MARK = "auphere:centro:"` y su expresión, con `organizer.self` como `_marker_of`;
  - `busy()` no devuelve como ocupado un evento con marca del centro, y lo devuelve aparte para la lectura del centro;
  - `_using()` mira también `reservation_center_calendar`, así que `_activated` y `_pick` no se llevan el del centro;
  - la puerta gana `create_event(conn, calendar_id, start, end, title, description, tz)`. `create_busy` pasa a llamarla con «Ocupado».

  _Requisitos: 2.7, 2.8, 3.5, 6.3, 8.2_
- [x] T029 [US2] Nuevo `apps/api/src/nexus_api/services/reservations/center_calendar.py`:
  - **Lecturas:** `center_title()` y `fingerprint()`, y `center_row()` con el estado de pantalla.
  - **`settle_center()`:** sin elegir el principal; caducidad de una hora.
  - **`_remove_center()`:** reservas no vivas, otro calendario, la desconexión; a la referencia vía `_own_tx`.
  - **`_write_center()`:** como mucho 100, borra y reescribe si cambia la huella.
  - **`_read_center()`:** solo eventos con marca del centro; repara, adopta y borra.
  - **`sync_center()`:** todo con `CENTER_BUDGET = 90 s` de reloj monótono, `try` por paso y error a su fila.
  - **`refresh_center()`:** 10 escrituras y 10 s como mucho.

  _Requisitos: 2.1–2.7, 3.1–3.8, 5.3, 7.1, 7.6, 7.7_
- [x] T030 [US2] Conectar el centro a la pasada:
  - `sync_tenant` llama a `sync_center` al final, después de `_read_business_busy` y fuera de `only`;
  - `has_work` es cierto con fila del centro o referencias por quitar;
  - `let_go_of` recibe también las conexiones del centro, desde `apps/api/src/nexus_api/services/tenant_lifecycle.py`.

  El cron `reservation_calendar_cron.py` no cambia.
  _Requisitos: 3.8, 7.4, 7.5_
- [x] T031 [US2] En `apps/api/src/nexus_api/services/reservations/configure.py`, las operaciones del centro: `center_link`, `center_revoke_link`, `center_connect`, `center_calendars`, `center_choose`, `center_disconnect` y `center_refresh`.
  - **Sin `need("services")`.**
  - **La identidad** es `tenant_<slug>_center`.
  - **Los códigos:** 409 y 422 como en `contracts/center-calendar.md`.
  - **El choque:** `IntegrityError` dentro de `begin_nested()` pasa a 409 `calendar_in_use`.
  - **Auditoría:** el actor, sin la identidad del proveedor.
  - **Lo antiguo:** nunca lee `_business_google`; la conexión de la spec 023 no se reutiliza.

  _Requisitos: 8.1, 4.1–4.7, 6.1, 6.2, 6.4, 6.5, 7.1, 9.4_
- [x] T032 [US2] Rutas y esquemas:
  - en `apps/api/src/nexus_api/api/console/lite/reservas_schemas.py`, `SettingsOut.center_calendar: CalendarStatus` y `used_by` en los calendarios;
  - en `apps/api/src/nexus_api/api/console/lite/reservas.py`, las rutas lite del centro;
  - en `apps/api/src/nexus_api/api/console/reservas.py`, las del partner, con `client_scope` y `clients:write`. Ahí `calendar_name` va nulo.

  _Requisitos: 4.5, 6.4, 9.1, 9.2, 9.3, 10.5_
- [x] T033 [US2] En `apps/api/src/nexus_api/api/console/channel_signup.py`, despachar por canal en `GET /{token}` y en `…/calendar/start|refresh` y `PUT …/calendar` (hoy, líneas 179, 322, 328 y 342):
  - `calendar_center` usa las operaciones del centro;
  - `LinkInfoOut` sin `staff_name`;
  - el mismo límite de intentos y la misma cookie.

  _Requisitos: 5.1–5.7, 10.1, 10.4_
- [x] T034 [US2] Consola, datos y acciones:
  - `apps/console/src/lib/backend.ts`: `channel` admite `"calendar_center"`;
  - `lib/backend/reservas.ts` y `lib/backend/reservas-partner.ts`: llamadas y tipos del centro;
  - `app/(console)/reservas/actions.ts`, `settings-actions.ts` y `app/(console)/clients/[ref]/business/reservas-actions.ts`: acciones con `settleAction`;
  - `components/reservas/settings/actions-context.tsx`: las acciones del centro.

  _Requisitos: 4.3, 4.5, 9.2_
- [x] T035 [US2] Nuevo `apps/console/src/components/reservas/settings/center-calendar.tsx`, `CenterCalendarSection`:
  - la fila con los siete estados;
  - la cuenta, y el calendario solo en la consola del cliente;
  - «Enviar enlace / Copiar de nuevo», «Anular», «Comprobar» y «Desconectar», con un diálogo que dice la cuenta y que se quitarán las citas por venir;
  - en la del cliente, además, «Ir a Google» y «Cambiar calendario».

  Reutiliza la fila y el diálogo de `staff-calendars.tsx`. Los textos, en `i18n/lanes/reservas.ts`, con el nombre «Calendario del centro» / «All-bookings calendar» y distinto del «Google del negocio».
  _Requisitos: 4.3, 4.5, 7.2, 8.3, 9.1, 9.2_
- [x] T036 [US2] Montarla:
  - primera fila del bloque «Calendarios de Google» de `reservas-business-section.tsx`;
  - encima de `StaffCalendarsSection` en `services-settings.tsx`.

  _Requisitos: 1.2, 1.5_
- [x] T037 [US2] En `apps/console/src/app/connect/calendar/` (`page.tsx`, `actions.ts`, `calendar-connect.tsx`), la variante del centro:
  - aceptar `calendar_center` (líneas 37, 40 y 38 de `actions.ts`);
  - los textos de 5.1;
  - ningún calendario marcado de antemano, el aviso de un calendario solo para reservas, y los que usa un profesional deshabilitados con «Lo usa ‹nombre›».

  _Requisitos: 5.1, 5.3, 5.4, 5.5_

**Checkpoint H2**: T008 a T027 en verde, y la guía de validación en local en servicios.

**Notas de la implementación (2026-12-09)**:

- **T020:** la prueba del candado comprueba que, con la transacción de la pasada aún abierta, otra conexión cambia la reserva al momento (`lock_timeout` de 1 s). Es lo que pide la 043 (12.18) y no depende de esperar los 5 s de `LOCK_TIMEOUT`.
- **T024:** las dos pruebas están en `test_100_center_link.py`. La página del enlace de un profesional elige por el mismo `configure.choose`, así que la de la lite cubre las dos.
- **T028:** `create_busy` no se tocó: los profesionales siguen escribiendo «Ocupado» por el mismo camino de siempre. `create_event` es solo del centro.
- **T029:** la pasada del centro lee y repara antes de escribir. Así, un evento borrado o movido a mano vuelve en la misma pasada, no en la siguiente.
- **Orden de trabajo:** en H2 el servicio (T028 a T030) se escribió antes que sus pruebas. Las de rutas (T021 a T023) sí se vieron en rojo primero: 17 de 19.
- **Repaso de la pasada (2026-12-09), con cinco pruebas más:**
  - cada borrado va por separado: uno que falla se reintenta en la pasada siguiente y no frena a los demás;
  - un calendario antiguo que ya no deja borrar no deja sin permiso al nuevo;
  - desconectar se rinde a la hora y revoca igual, como `_finish_disconnects` de la 043;
  - cada llamada del centro a Google se corta con lo que queda de sus 90 s, porque el cliente de Composio no tiene tope propio;
  - «Llegó» y «Hecha» conservan su evento. Las tres decisiones están en «Decisiones tomadas sin Luis» de la spec.

---

## Fase 5: Historia 3 — El calendario del centro en aforo (P3)

**Objetivo**: en aforo, el centro es el único calendario. Sale en Reservas y en los ajustes del cliente, con «‹N› personas · ‹cliente›», y sobrevive al cambio de modo.

**Prueba independiente**: un cliente de prueba en aforo conecta el centro, y una reserva para 4 sale como «4 personas · Ana».

### Pruebas (rojo primero)

- [x] T038 [P] [US3] En `test_reservations_center_title.py`: aforo «4 personas · Ana», «1 persona», sin nombre «4 personas», pendiente con prefijo, y el modo de la reserva manda sobre el del cliente.
  _Requisitos: 2.3, 2.4, 7.3_
- [x] T039 [P] [US3] En `test_calendario_del_centro.py`:
  - en aforo, la pasada escribe las reservas sin profesional y `settle_pending` no falla sin filas de profesionales;
  - de servicios a aforo (`apply_choice`), el centro sigue conectado y los profesionales se desconectan;
  - las reservas canceladas por el cambio se quitan del centro;
  - las nuevas llevan el título de aforo.

  _Requisitos: 2.1, 7.3_
- [x] T040 [P] [US3] En `reservas-sections.test.tsx`, en aforo el bloque «Calendarios de Google» tiene solo la fila del centro y el analista la ve sin controles.
  _Requisitos: 1.2, 1.4_
- [x] T041 [P] [US3] En `apps/console/src/components/reservas/settings/__tests__/`, `capacity-settings` enseña la fila del centro.
  _Requisitos: 1.5_

### Implementación

- [x] T042 [US3] La rama de aforo en `center_title()` (`center_calendar.py`). En `admin.py`, `apply_choice` deja un comentario y una prueba de que no toca `reservation_center_calendar`.
  _Requisitos: 2.3, 7.3_
- [x] T043 [US3] Montar `CenterCalendarSection`:
  - en el modo aforo de `reservas-business-section.tsx`, dentro del bloque «Calendarios de Google»;
  - en `capacity-settings.tsx`, en su propio bloque.

  _Requisitos: 1.2, 1.5_

**Checkpoint H3**: T038 a T041 en verde.

**Notas de la implementación (2026-12-09)**:

- **T038:** manda el modo del cliente, no uno de la reserva: es lo que dicen 2.2, 2.3 y 7.3, y las reservas no guardan modo. La tarea decía lo contrario por error.
- **T038 y T039:** la rama de aforo de `center_title()` se escribió en la base, con la de servicios, así que estas pruebas pasaron a la primera. No se vieron en rojo.
- **7.4:** se añadió una prueba más: con el módulo apagado, el centro sigue escribiendo.
- **Consola (T027, T034–T037, T040, T041, T043):**
  - **Estructura:** lo común de las dos filas está en `calendar-shared.tsx`. En servicios, la fila del centro es la primera de la lista de `StaffCalendarsSection`. En aforo es su propio bloque «Calendarios de Google», el último en las dos consolas.
  - **Pruebas:** las del agente se vieron en rojo (25 de 178, más el archivo nuevo que no cargaba) y luego en verde. La consola entera da 3282 en verde, con lint, tipos y `next build` limpios.
  - **Sin probar en navegador.**

---

## Fase 6: Cierre

- [x] T044 [P] Enmendar `specs/043-reservas/spec.md`:
  - **10.3:** el centro lleva profesional, servicio y cliente;
  - **12.4:** exclusividad con el centro;
  - **12.13:** la lectura antigua ignora la marca del centro;
  - **12.15:** dejar Servicios no desconecta el centro;
  - **12.8:** borrar el cliente revoca el centro.

  Cada una con fecha y enlace a la spec 100.
  _Requisitos: 11.1_
- [x] T045 [P] Enmendar `specs/097-reservas-del-partner/spec.md`, 11.1, con la nota del calendario del centro (los nombres van a Google, no al partner).
  _Requisitos: 11.2_
- [x] T046 [P] Contarlo en `docs/reservas.md`:
  - el centro, su marca, su identidad y su tope de tiempo;
  - que solo refleja;
  - la exclusividad;
  - el ciclo de vida.

  En `docs/console.md`, dónde están los calendarios y la fila del centro.
  _Requisitos: 11.3_
- [x] T047 Regenerar el esquema de la app:
  - `cd apps/api && uv run python scripts/export_openapi.py`;
  - `pnpm --dir apps/mobile gen`;
  - `./scripts/verify.sh mobile` en verde.

  _Requisitos: 9.1_
- [x] T048 Barrido de alcance: `apps/api/tests/isolation/test_console_scope.py` cubre solo las rutas nuevas del partner. Si una necesita su caso (POST sin cuerpo, DELETE), se añade al barrido, y las de la lite dan 403 al partner.
  _Requisitos: 10.5_
- [x] T049 Prueba fija de identidades en `test_100_center_link.py`: `tenant_<slug>_center` no coincide con `tenant_<otro slug>` para ningún slug válido (`_SLUG_RE` sin guion bajo).
  _Requisitos: 4.6, 10.1_
- [x] T050 Las cuatro puertas de UI del espacio de trabajo, sobre el bloque movido (H1), la fila del centro y la página del enlace:
  - `ui-states-checklist`;
  - `a11y-audit`;
  - `responsive-audit` (360 px, 768 px y textos en alemán);
  - `design-tokens`.

  Sin 🔴 pendientes.
  _Requisitos: 1.1–1.5, 5.1, 9.1_
  **Hecho el 2026-12-09, en estático, sin navegador:** ningún 🔴.
  - **Arreglado:** el nombre accesible en inglés de «Send link» del centro no contenía lo visible (WCAG 2.5.3).
  - **🟡 heredados**, iguales en la fila de un profesional; quedan para otra ronda:
    - «Anular» sin estado ocupado;
    - «Comprobar» calla si vuelve sin conectar;
    - nombres accesibles que no empiezan por lo visible («Elegir…», «Reconnect…», «Copy … again»);
    - «Lo usa ‹nombre›» se trunca sin `title` en el diálogo de elegir.
- [x] T051 Verificar:
  - `./scripts/verify.sh lint` (ruff y `mypy --strict`);
  - las suites tocadas de la API: `tests/integration/reservas/` del calendario, `tests/isolation/test_center_calendar_isolation.py` y `test_console_scope.py`;
  - la suite entera del worker, con `uv run --with lupa`;
  - `./scripts/verify.sh js`;
  - `next build` de la consola.

  _Requisitos: 3.8, 10.1–10.5_
  **Hecho el 2026-12-09:**
  - `verify.sh lint`, en verde;
  - las suites tocadas de la API, juntas: 2121;
  - el worker con `lupa`: 1431;
  - `verify.sh js` y `next build`, en verde (28/28 páginas);
  - `verify.sh mobile`: 1055.
- [x] T052 `/cso` sobre el diff: la página pública con token, el alcance por tenant y los datos personales que salen a Google. Nada 🔴 sin mitigar o aceptar por escrito.
  _Requisitos: 10.1–10.5, 2.6_
  **Hecho el 2026-12-09:** sin hallazgos por encima del umbral (modo daily, `--diff`). El informe está en `.gstack/security-reports/` (local, ignorado por git). Dos notas informativas:
  - el riesgo aceptado por Luis: quien abre el enlace podría conectar otra cuenta;
  - un enlace del centro ya usado sigue enseñando la cuenta y el nombre del calendario a quien tenga la URL. Es igual que el enlace de un profesional en la 097.
- [ ] T053 El guion de commits para Luis (sin ejecutar `git commit`) y, con su visto bueno, el PR a `develop`. Después, en staging:
  - la guía de validación, pasos 1 a 7;
  - medir cuánto tarda cada escritura del proveedor (CE-003).

  _Requisitos: CE-001–CE-008_
- [ ] T054 Actualizar el artifact de la guía de la 097 (`5b9579dd-…`): los pasos y capturas del calendario pasan a Reservas, y se añade el calendario del centro.
  _Requisitos: 1.1, 11.3_

---

## Dependencias y orden

- **Fase 1** antes de todo.
- **H1 (fase 2)** no depende de nada más: se puede fusionar sola.
- **La base (fase 3)** bloquea H2 y H3.
- **H2** antes de H3: H3 reutiliza la pasada, las rutas y la pieza.
- **El cierre** al final. T047 tras T032, y T050 tras T036, T037 y T043.

### En paralelo

- T008 a T012 entre sí, en un archivo pero independientes. T016 a T027 entre sí: cada una es su caso.
- T044, T045 y T046 entre sí.
- La consola (T034 a T037) puede ir en paralelo con la API (T028 a T033) una vez fijado el contrato.

## Estrategia

1. **H1 sola:** el movimiento que Luis vio en la captura. Es el PR más corto y se ve en staging en un día.
2. **Base y H2:** el centro en servicios, donde está Cultor y la mayoría.
3. **H3:** aforo.
4. **Cierre**, `/cso` y el PR.
