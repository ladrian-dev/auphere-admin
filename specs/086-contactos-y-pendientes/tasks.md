# Tareas: un contacto, una forma de encontrarlo, y los pendientes de la revisión

**Entrada:** [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/contacts-api.md](contracts/contacts-api.md) y [quickstart.md](quickstart.md).

**Pruebas:** no son opcionales (constitución §VII). Cada prueba se escribe, se ve en rojo y solo entonces se implementa. Ningún `skip`.

**Orden:** las fases son las del plan, y **cada una se puede fusionar sola**. La parte B (fase 2) no depende de nada. La parte A va de las reglas (fase 3) a la pantalla (fase 4), al agente (fase 5) y, sola y al final, a los mensajes que entran (fase 6).

**Al probar:** solo las pruebas de lo tocado, más `./scripts/verify.sh lint`; en la consola, vitest de lo tocado, `tsc`, eslint y `next build`. La base es propia (`nexus_test_086`, Redis 12) y nunca se comparte con otra sesión.

## Formato

`- [ ] T### [P] [US#] Qué y dónde`, con `_Requisitos: N.m_` debajo.
- `[P]`: se puede hacer en paralelo (otros ficheros, sin depender de una tarea abierta).
- `[US#]`: la historia de la spec (US1 a US7).

---

## Fase 1 — Preparación

- [x] T001 Preparar la base propia: `nexus_test_086` en la migración `0244` (`alembic upgrade head`) con `NEXUS_REDIS_URL=redis://localhost:6379/12`. Después, `uv sync --extra dev` en `apps/api` y `pnpm install` en la raíz del worktree.
  _Requisitos: —_

---

## Fase 2 — Los pendientes de la revisión (parte B)

**Objetivo:** los once pendientes, cada uno con su prueba. Es independiente de la parte A y se puede fusionar sola.
**Prueba de la fase:** las pruebas nuevas en verde, y `verify.sh lint` y la consola en verde.

### Historia 5 — Reservas y Bandeja en vivo

- [x] T002 [P] [US5] **Pruebas en rojo de UI-3.**
  - **La acción**, en `apps/console/src/app/(console)/reservas/__tests__/actions.test.ts`: `reservasScreenAction` responde `401` con `session_expired` si no hay sesión (`resolvePrincipal` → `anonymous`), y `403` con `forbidden` si falta el módulo `reservas`.
  - **La pantalla**, en `apps/console/src/components/reservas/__tests__/live-data.test.tsx`: con 401, lleva a `/login?from=/reservas…` (con la query); con 403, cambia los datos por «Ya no tienes acceso a Reservas», sin el aviso de datos viejos.

  _Requisitos: 6.1, 6.2_
- [x] T003 [US5] **UI-3.**
  - `reservasPrincipal` y `reservasScreenAction` (`reservas/actions.ts:48-52,102-108`) distinguen los dos casos.
  - `reservas-view.tsx` (`:108,188`) actúa según la respuesta, como el `guard` de `inbox-view.tsx:150-153`.
  - Textos nuevos en `i18n/lanes`, en español e inglés.

  _Requisitos: 6.1, 6.2_
- [x] T004 [P] [US5] **Pruebas en rojo de UI-4**, en `apps/console/src/components/live/__tests__/inbox-alerts.test.tsx`. Se montan dos instancias, que hacen de dos pestañas, con un `BroadcastChannel` y un `navigator.locks` falsos compartidos. Tiene que pasar:
  - un mensaje (`message_id`) suena una sola vez;
  - si otra pestaña anuncia esa conversación abierta y a la vista, no suena en ninguna;
  - sin `navigator.locks`, una marca en `localStorage` hace lo mismo;
  - un anuncio de visibilidad caduca a los 15 s.

  El fixture lleva `message_id`.
  _Requisitos: 6.3, 6.4_
- [x] T005 [US5] **UI-4.** Un `live/tab-sync.ts` nuevo con el canal `nexus-inbox`:
  - **Visibilidad:** cada pestaña anuncia la conversación que tiene abierta y a la vista, lo renueva cada 10 s y el anuncio caduca a los 15 s.
  - **Sonido:** lo pide la primera pestaña que consigue `navigator.locks.request("chime:"+id, {ifAvailable: true})`.

  `inbox-alerts.tsx` (`:12-16,30-44`) y `chime.ts` pasan a usarlo.
  _Requisitos: 6.3, 6.4_
- [x] T006 [P] [US5] **Prueba en rojo de UI-7**, en `live/__tests__/live-stream.test.tsx`: con un evento cada 100 ms durante 5 s, la relectura de cada clave salta al menos cada 2 s.
  _Requisitos: 6.5_
- [x] T007 [US5] **UI-7.** `later()` (`live/live-stream.tsx:61-64`) gana una espera máxima de 2000 ms, sin cambiar los 300 y 400 ms de espera normal.
  _Requisitos: 6.5_

### Historia 6 — Métricas y Consumo

- [x] T008 [P] [US6] **Pruebas en rojo de BE-3.** Un freno con `outcome` `retried` o `grader_fallback` no hace `handed_to_person`; con `handed_off`, sí. Van en:
  - `tests/integration/improvement/test_suggestions.py`;
  - `tests/unit/test_083_cycles.py`;
  - `tests/integration/console/test_client_report.py` (`:359-364` ya siembra `retried` y `handed_off`).

  _Requisitos: 7.1_
- [x] T009 [US6] **BE-3.** En `services/improvement/performance.py`, la auditoría `agent.booking_brake` solo cuenta con `after_json["outcome"] == "handed_off"`. Hay que cambiarlo en `handed_to_person` (`:170-184`) y en `person_signals` (`:419-451`), con el patrón de `assemble_incidents` (`:364`).
  _Requisitos: 7.1_
- [x] T010 [P] [US6] **Prueba en rojo de BE-4**, en `tests/integration/console/test_client_report.py`: un cliente con `ReservationSettings` y sin el módulo `reservas` no tiene Agenda ni Recordatorios. `Pilot.reservas()` (`:211-214`) gana un `ClientAccess(modules=["reservas"])` donde la prueba lo necesite (patrón en `:655-659`).
  _Requisitos: 7.2_
- [x] T011 [US6] **BE-4.** `_agenda` (`services/client_report.py:420-424`) mira `ClientAccess.reservas_on`, como `_autoclose` (`:491-499`).
  _Requisitos: 7.2_
- [x] T012 [P] [US6] **Pruebas en rojo de UI-5.**
  - **La API:** `GET /console/usage/clients` responde a quien tiene `usage:read` (facturación incluida) con `{ref, name}` de los clientes del partner, ordenados por nombre. No devuelve los de otro partner (`test_console_scope` la cubre sola).
  - **La consola**, en `apps/console/src/app/(console)/usage/__tests__/usage-v2.test.tsx` (nuevo): las opciones salen de esa ruta, el cliente de `?client=` está siempre entre ellas, y el selector funciona aunque falle `usageSummary`.

  _Requisitos: 7.3, 7.4_
- [x] T013 [US6] **UI-5.**
  - La ruta va en el router de uso de la consola de partners (`api/console/usage*.py`), con `usage:read`, y su llamada en `lib/backend.ts`.
  - `usage-v2.tsx` (`:63,78-80,113`) saca de ahí las opciones.
  - `spend-by-day.tsx` (`:59-65`) enseña el cliente de la URL.

  _Requisitos: 7.3, 7.4_
- [x] T014 [P] [US6] **Prueba en rojo de UI-6**, en `apps/console/src/app/(console)/clients/[ref]/report/__tests__/route.test.ts`, que sustituye a `page.test.ts`:
  - facturación va a `/usage?client={ref}`;
  - sin sesión, a `/login?from=…`;
  - sin `usage:read`, a `/`.

  _Requisitos: 7.5_
- [x] T015 [US6] **UI-6.** `clients/[ref]/report/route.ts` sustituye a `page.tsx`: un manejador de ruta no pasa por el layout. Comprueba la sesión y el permiso como `app/api/billing/charges/[id]/invoice/route.ts:19-20`.
  _Requisitos: 7.5_
- [x] T016 [P] [US6] **Prueba en rojo de UI-8**, en `components/metrics/__tests__/metrics-model.test.ts`: con `locale` `en`, los días de `dayColumns` y `weekdayColumns` salen en inglés.
  _Requisitos: 7.6_
- [x] T017 [US6] **UI-8.** `DAY_LONG`, `DAY_NUM`, `WEEKDAY` y `WEEKDAY_LONG` (`metrics-model.ts:110-113`) pasan a construirse por `locale`, como los de `:182-191`. `conversations-section.tsx` (`:132,140`) les pasa `useLocale()`.
  _Requisitos: 7.6_

### Historia 7 — Cerrojos y una sola cuenta

- [x] T018 [P] [US7] **Prueba de aislamiento en rojo (garantía 7)**, en `tests/isolation/test_086_judge_sees_only_its_agent.py`. Dos negocios, A y B, con prompts y conocimiento distintos. La prueba de A, con un juez que captura `messages[1]["content"]` (patrón de `tests/integration/builder/test_the_judge_sees_what_the_agent_knows.py:88-110`), no contiene nada de B. Una pasada cuyo `agent_config_id` es de otro agente de A no le da al juez el prompt de ese otro agente.
  _Requisitos: 8.1, 8.2_
- [x] T019 [US7] **CSO-1.** `_version_prompt` (`apps/worker/src/nexus_worker/jobs/handlers/agent_tests.py:409-427`) filtra además por `AgentConfig.agent_id == run.agent_id`. Tras la revisión de seguridad, además, la pasada con la versión de otro agente falla sin llamar al modelo (`run_suite`, `stopped=version_of_another_agent`); spec 8.2 enmendada.
  _Requisitos: 8.2_
- [x] T020 [P] [US7] **Pruebas en rojo de la cuota.**
  - En `tests/unit/test_endpoint_console_channels.py`: para un cliente con WhatsApp, Instagram, Messenger y `qa_playground`, `channels_overview` da lo mismo que `count_connected_channels`.
  - En `tests/unit/test_086_internal_providers.py` (nuevo): los seis módulos que listan los canales internos usan `channel_quota.INTERNAL_PROVIDERS`.

  _Requisitos: 8.3_
- [x] T021 [US7] **La cuota.** `api/console/channels.py` (`:234-245,283-287`) usa `count_connected_channels`. Usan `channel_quota.INTERNAL_PROVIDERS`:
  - `services/agents.py:44`;
  - `agent_publish.py:148`;
  - `api/console/lite/usage.py:278`;
  - `services/agent_spec/review.py:390`;
  - `services/inbox_view.py:47`;
  - `services/console_traffic.py:17-22`.

  _Requisitos: 8.3_
- [ ] T022 [US7] ⏸ **Espera a que el PR 81 (spec 084) esté en `develop`.**
  1. Rebasar.
  2. **Prueba en rojo** en `tests/integration/builder/test_client_builder_and_copilot.py`: dos `POST …/business/builder` sin cuerpo seguidos devuelven el mismo `job_id`, y hay un solo trabajo.
  3. **Implementarlo** en `api/console/client_builder.py`: se reutiliza el trabajo `client_builder` vivo sin `input.only`, con el candado de dos claves (`'builder-full'`, tenant), como la 084.

  _Requisitos: 8.4_

**Punto de control:** la parte B se puede fusionar aunque T022 espere.

---

## Fase 3 — Las dos reglas (parte A, base)

**Objetivo:** una sola regla para encontrar a una persona y otra para saber a qué teléfono escribirle. Las usan Reservas, la lista de espera, el outbox, el envío y el agente; el worker al recibir, todavía no.
**Prueba de la fase:**
- una cita con el teléfono de un contacto con BSUID, o con `52` frente a `521`, va a ese contacto;
- el recordatorio de un contacto con BSUID sale a su teléfono;
- nada se escribe al id de Meta.

### Historia 2 — Una sola regla para saber quién es cada persona

- [x] T023 [P] [US2] **Pruebas unitarias en rojo**, en `apps/api/tests/unit/test_086_contact_identity.py`.
  - `phone_key`: solo cifras, al menos 7, y `None` si no llega.
  - `phone_forms`: `52` más 10 cifras equivale a `521` más las mismas 10. Ningún otro país.
  - Mismo número con o sin `+`, espacios, guiones o paréntesis.
  - Dos números que no son formas del mismo no coinciden.

  _Requisitos: 1.2, 1.5_
- [x] T024 [P] [US2] **Pruebas de integración en rojo**, en `apps/api/tests/integration/contacts/test_086_identity.py`. `find_person`:
  - busca por `bsuid`; después por el teléfono, en sus formas, contra `phone`, `identifier` y `+identifier`; después por el `identifier`;
  - si hay varias coincidencias, devuelve la más antigua (`created_at`, y luego `id`);
  - nunca reescribe `identifier`;
  - devuelve `None` si no encuentra a nadie.

  _Requisitos: 1.1, 1.3, 1.4_
- [x] T025 [US2] **Implementar** `apps/api/src/nexus_api/services/contacts/__init__.py` e `identity.py`:
  - `phone_key`, que sustituye a `phone_digits` (`services/reservations/core.py:377-381` lo reexporta para no romper a quien lo llama);
  - `phone_forms`;
  - `find_person(session, *, bsuid=None, phone=None, identifier=None)`, que filtra por el cliente del contexto además de la RLS.

  _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5_
- [x] T026 [P] [US2] **Pruebas en rojo**, en `apps/api/tests/integration/reservas/test_086_reservas_find_the_person.py`: una cita o una entrada de la lista de espera con el teléfono de un contacto con BSUID (teléfono en `phone`) va a ese contacto; con `+52 55…` frente a `521 55…`, también. Un contacto nuevo creado desde Reservas guarda además `phone`.
  _Requisitos: 1.1, 1.6, 2.3_
- [x] T027 [US2] **Implementar.** `contact_customer` (`core.py:384-407`) usa `find_person` y, al crear, guarda `phone`. La lista de espera (`api/console/lite/reservas.py:1346`) pasa por él.
  _Requisitos: 1.1, 1.6, 2.3_

### Historia 3 — Se avisa a cada persona por donde se le puede escribir

- [x] T028 [P] [US3] **Pruebas en rojo**, en `apps/api/tests/integration/contacts/test_086_reach.py` y `tests/integration/reservas/test_worker_outbox.py`. `whatsapp_phone`:
  - devuelve el teléfono de la cita; si no, `phone`; si no, `identifier`, solo con una conversación de WhatsApp;
  - un contacto de Instagram o Messenger sin teléfono da `None`, y un BSUID nunca es teléfono.

  Además:
  - el recordatorio de un contacto con BSUID y teléfono sale a su teléfono;
  - si no hay canal, el aviso queda `skipped` con `no_channel` y el historial lo dice;
  - ningún aviso de Reservas sale por Instagram ni por Messenger.

  _Requisitos: 4.1, 4.2, 4.3, 4.5_
- [x] T029 [US3] **Implementar** `apps/api/src/nexus_api/services/contacts/reach.py`, sacado de `services/quedate/accounts.py:255-277`, que pasa a usarlo. Pasan a usar `reach` y `find_person`:
  - `services/reservations/automation.py:609-612`;
  - `apps/worker/src/nexus_worker/streams/reservation_outbox_cron.py:213-220` (`_find_customer` → `find_person`);
  - el destinatario de WhatsApp en `streams/outbound.py:638-695`;
  - `_contact` en `apps/mcp/src/nexus_mcp/servers/reservas/tools.py:182-187`.

  _Requisitos: 4.1, 4.3, 4.5_
- [x] T030 [US3] **Que la agenda diga cuando un aviso no salió por falta de canal.** Si la ficha de la cita ya enseña el historial `notify_failed`, una prueba vitest lo fija. Si no, primero la prueba en rojo y después el cambio en la ficha de la cita (`components/reservas/…/booking-detail.tsx`).
  _Requisitos: 4.2_

**Punto de control:** la fase 3 se puede fusionar sola. Se acaban los duplicados nuevos por teléfono y los avisos a ids de Meta.

---

## Fase 4 — Elegir el contacto (parte A, pantalla)

**Objetivo:**
- buscar contactos;
- crear una cita, una entrada de la lista de espera o una llegada sin cita con el contacto elegido;
- «Crear cita» desde la Bandeja.

**Prueba de la fase:** la prueba independiente de la historia 1. Se elige un contacto de Instagram sin teléfono, se pide el teléfono, la cita queda en él, no hay duplicado y el freno la encuentra.

### Historia 4 — La búsqueda de contactos, pieza del cliente

- [x] T031 [P] [US4] **Pruebas en rojo**, en `apps/api/tests/integration/console/lite/test_086_contacts.py`, con `GET /console/lite/contacts` (contrato §1) y `/contacts/{id}` (§2).
  - **Qué busca:** por nombre, @usuario, teléfono e identificador con forma de teléfono, este último en sus formas.
  - **Cuántos y en qué orden:** `limit` 8 por defecto y 20 como máximo; primero la actividad más reciente, y los que no tienen ninguna, al final.
  - **Qué devuelve:** `channels` en lista. Un contacto de Instagram con teléfono guardado y una conversación de WhatsApp tiene los dos.
  - **Errores:** `q` de menos de 2 caracteres o de más de 80 da `422`. Sin el módulo de Bandeja, `403`; un partner, también `403`.

  _Requisitos: 5.1, 5.2, 5.4, 5.5_
- [x] T032 [P] [US4] **Prueba de aislamiento en rojo (garantías 1 y 8)**, en `apps/api/tests/isolation/test_086_contacts_scope.py`:
  - la búsqueda y la ficha nunca devuelven contactos de otro cliente;
  - un id ajeno da el mismo `404` que uno que no existe;
  - crear una cita, una entrada de la lista de espera o una llegada sin cita con un `customer_id` ajeno da `404 contact_not_found`, igual que uno que no existe, y no crea nada.

  _Requisitos: 5.2, 2.7_
- [x] T033 [US4] **Implementar.**
  - `services/contacts/search.py`, con `ContactSummary` y `last_activity_at` sacado de `conversations.last_message_at`;
  - `api/console/lite/contacts.py`, con `lite_scope("inbox")`, montado en `api/console/lite/__init__.py`.

  _Requisitos: 5.1, 5.2, 5.3, 5.4_

### Historia 1 — La cita va al contacto de verdad

- [x] T034 [P] [US1] **Pruebas en rojo**, en `apps/api/tests/integration/reservas/test_086_pick_the_contact.py`.
  - **Elegir un contacto:** con el `customer_id` de un contacto de Instagram, la cita o la entrada va a él y el número de contactos no cambia.
  - **Sin teléfono:** si el contacto no tiene y no se escribe, `422 phone_required` en la cita y en la lista de espera; en la llegada sin cita, no.
  - **Teléfono escrito:** se guarda en el contacto, con `preferences.phone_by = "person"` y la fecha.
  - **Teléfono de otro contacto:** va en la cita, no en el contacto, y la respuesta lleva `phone_kept_on_booking: true`.
  - **Sin Bandeja:** un `customer_id` da `403`.
  - **El freno:** `load_customer_backing` encuentra la cita para la conversación de ese contacto.
  - **Un contacto borrado entre tanto** (retención de Meta): crear la cita da `contact_not_found` y no crea nada.

  _Requisitos: 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 1.4_
- [x] T035 [US1] **Implementar** (contrato §3).
  - **Esquemas** en `api/console/lite/reservas_schemas.py`:
    - `ContactIn.customer_id`, `WaitlistIn.customer_id`, `WalkinIn.customer_id` y `WalkinIn.phone`, los cuatro opcionales;
    - `phone_kept_on_booking` en las respuestas.
  - **Rutas:** las tres de `lite/reservas.py`.
  - **Servicio:** la comprobación va en `create_booking` (`core.py:618-626`) y en `waitlist.join`: `contact_not_found`, `phone_required`, y guardar el teléfono con `phone_by`.

  _Requisitos: 2.2, 2.3, 2.4, 2.5, 2.6, 2.7_
- [x] T036 [P] [US1] **Pruebas en rojo:** el `contact` del detalle de la Bandeja trae `customer_id` y `can_book` (`true` solo con Reservas). Van en las pruebas de la Bandeja del cliente (`tests/integration/console/lite/…inbox…`).
  _Requisitos: 3.1, 3.3_
- [x] T037 [US1] **Implementar** `ContactDetailOut` (`api/console/lite/inbox.py:166-174`), con `customer_id` y `can_book` (contrato §4).
  _Requisitos: 3.1, 3.3_
- [x] T038 [P] [US1] **Pruebas vitest en rojo**, en `apps/console/src/components/reservas/__tests__/contact-field.test.tsx`.
  - **Sugerencias:** salen mientras se escribe (acción simulada), con el icono del canal y el teléfono o el @usuario.
  - **Teclado:** flechas, Intro y Escape.
  - **Elegir:** fija el `customer_id`. Un contacto sin teléfono hace el teléfono obligatorio junto al campo.
  - **Avisos:** con `phone_kept_on_booking`, se dice. Sin Bandeja, el campo es nombre y teléfono, como hoy.
  - **Estados:** cargando (esqueleto), vacío, error con «Reintentar», parcial e ideal.
  - **axe** sin fallos.

  _Requisitos: 2.1, 2.4, 2.6, 2.8, 5.3_
- [x] T039 [US1] **Implementar.**
  - `components/reservas/contact-field.tsx`, un combobox accesible con `@nexus/ui`.
  - `lib/backend/contacts.ts` y, en `reservas/actions.ts`, `searchContactsAction` y `getContactAction`, más `customer_id` en las acciones de crear cita, llegada sin cita y lista de espera.
  - El campo se usa en `services/booking-dialog.tsx`, `capacity/capacity-booking-dialog.tsx`, `waitlist/add-waitlist-dialog.tsx` y `capacity/walkin.tsx`.
  - Textos nuevos en `i18n/lanes`.

  _Requisitos: 2.1, 2.2, 2.4, 2.5, 2.6, 2.8_
- [x] T040 [P] [US1] **Pruebas vitest en rojo.**
  - En `components/inbox/__tests__/contact-panel.test.tsx`: «Crear cita» sale con `can_book`, enlaza a `/reservas?new=1&contact={id}` y no sale sin Reservas.
  - En la prueba de `reservas-view`: `?new=1&contact=` abre «Nueva cita» con el contacto elegido, después de pedir su ficha; con un id que no vale, la abre vacía y lo dice.

  _Requisitos: 3.1, 3.2, 3.3_
- [x] T041 [US1] **Implementar.** «Crear cita» en `components/inbox/contact-panel.tsx`, con los tipos en `lib/backend/inbox.ts`. El overlay de `components/reservas/context.tsx` acepta un contacto, y `reservas-view.tsx` lee los parámetros.
  _Requisitos: 3.1, 3.2, 3.3_
- [x] T042 [US1] **Regenerar el OpenAPI de la app:** `apps/api/scripts/export_openapi.py` y `pnpm gen` en `apps/mobile`, con `./scripts/verify.sh mobile` en verde. La app no cambia más.
  _Requisitos: 2.2_

**Punto de control:** la fase 4 se puede fusionar. Es el MVP de BE-2.

---

## Fase 5 — El agente pide el teléfono

**Objetivo:** si el contacto del turno no tiene teléfono, el agente se lo pide antes de confirmar la cita.
**Prueba de la fase:** una reserva por Instagram con una cuenta sin teléfono. Sin teléfono, no se reserva; con él, se reserva y queda guardado.

- [x] T043 [P] [US3] **Pruebas en rojo de `reservas.create`**, junto a las de la herramienta.
  - **Sin teléfono:** si el contacto no tiene uno al que escribir y no viene `phone`, `phone_required` y no se crea nada.
  - **Con `phone`:** se reserva y se guarda en el contacto del turno, con `phone_by = "agent"`.
  - **Con el teléfono de otro contacto:** se reserva con el teléfono en la cita, no se guarda, y la respuesta es idéntica a la del caso anterior.
  - **El canal de la cita** es el de la conversación, no `whatsapp` fijo.

  _Requisitos: 4.4, 2.9_
- [x] T044 [P] [US3] **Prueba de aislamiento en rojo (garantía 8)**, en `apps/api/tests/isolation/test_086_agent_phone_scope.py`:
  - `phone` solo escribe en el contacto del turno;
  - reclamar el teléfono de otro contacto da la misma respuesta y no cambia ninguno de los dos contactos;
  - el texto que ve el modelo nunca dice de quién es un número.

  _Requisitos: 4.4, 2.9_
- [x] T045 [US3] **Ampliar los barridos, con su justificación** (spec 086, 4.4, en un comentario):
  - `tests/isolation/test_reservas_customer_axis.py` admite `phone` solo en `reservas.create`, y siguen siendo 9 herramientas;
  - `test_51`: `LEGIT_CUSTOMER_ARGS` y el techo de 31 a 32;
  - `services/agent_spec/validator.py:80-90`, para que el constructor no esconda `reservas.create`.

  _Requisitos: 4.4, 2.9_
- [x] T046 [US3] **Implementar.**
  - `CreateInput.phone` en `apps/mcp/src/nexus_mcp/servers/reservas/schemas.py:179-197`.
  - En `Create` (`tools.py:602-689`): `phone_required`, guardar el teléfono con R4, y el canal de la conversación del turno.
  - La descripción de la herramienta dice que pida el teléfono cuando falte.

  _Requisitos: 4.4_

---

## Fase 6 — Los mensajes que entran (sola y al final)

**Objetivo:** el worker encuentra a la persona con la regla única.
**Prueba de la fase:** la prueba de aislamiento por la puerta real del worker.

- [x] T047 [P] [US2] **Prueba de aislamiento en rojo (garantía 8)**, en `apps/api/tests/isolation/test_086_inbound_identity.py`. Entra por el despachador del worker con un evento de WhatsApp, no llamando a la función:
  - un contacto creado desde la agenda con `52…` recibe en el mismo contacto el mensaje de `521…`;
  - dos números distintos nunca caen en el mismo contacto;
  - un contacto de Instagram con teléfono guardado recibe los mensajes de WhatsApp de ese número (la vinculación aceptada).

  _Requisitos: 1.1, 1.2, 1.5_
- [x] T048 [US2] **Implementar.** La búsqueda de `upsert_customer` (`apps/worker/src/nexus_worker/persistence/messages.py:47-147`) usa `find_person`; conserva su lógica de actualizar y el aviso del conflicto entre el BSUID y el teléfono. Se pasan las pruebas del worker de `persistence` y del despachador.
  _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5_

---

## Fase 7 — Duplicados, documentación y cierre

- [x] T049 [P] [US4] **Prueba unitaria en rojo**, en `apps/api/tests/unit/test_086_duplicate_contacts.py`: agrupar por la clave de teléfono y sus formas cuenta los grupos de más de un contacto por cliente, sin escribir nada.
  _Requisitos: 5.6_
- [x] T050 [US4] **Implementar** `apps/api/scripts/count_duplicate_contacts.py`, de solo lectura y cliente a cliente con `tenant_scoped_session`, como `release_out_of_audience_waits.py`. Da una tabla con `tenant_id`, slug y grupos.
  _Requisitos: 5.6_
- [x] T051 **CE-007.** Escribir en `research.md` la lista de lo que necesitará la pestaña Contactos y lo que ya cubre el contrato de búsqueda y ficha: listar, buscar, la ficha con sus canales, sus citas, sus conversaciones, notas, etiquetas y recordatorios.
  _Requisitos: 5.1, 5.3_
- [x] T052 **Documentación**, en el mismo commit que el código de cada fase:
  - `docs/reservas.md`: elegir el contacto, el teléfono obligatorio y los avisos;
  - `docs/consola-lite.md`: la búsqueda de contactos y «Crear cita»;
  - `docs/canales.md`: la regla única, `52`/`521`, y la vinculación por teléfono con su riesgo;
  - `docs/console.md`: Consumo, Métricas y la dirección vieja del informe;
  - `docs/agentes.md`: el agente pide el teléfono, y el freno en Rendimiento.

  _Requisitos: todos_
- [x] T053 **Verificación por fase:**
  - `./scripts/verify.sh lint`;
  - pytest de lo tocado, más `tests/isolation/test_console_scope.py` y los barridos de la fase 5;
  - las pruebas del worker de lo tocado;
  - la consola: vitest de lo tocado, `tsc`, eslint y `next build`;
  - `verify.sh mobile` después de T042.

  _Requisitos: todos_
- [x] T054 **Las puertas de UI**, sobre el campo de contacto, los diálogos de Reservas, «Crear cita», el selector de Consumo y el estado sin acceso de Reservas: `ui-states-checklist`, `a11y-audit`, `responsive-audit` y `design-tokens`. Después, `/cso` sobre el diff, por aislamiento y por entrada no confiable. Sin ningún 🔴 abierto.
  _Requisitos: 2.1, 3.1, 6.2, 7.3, 7.4_
- [ ] T055 **Staging:** los pasos 1 a 7 de `quickstart.md` § «En staging». Medir la búsqueda con el cliente más grande (CE-004), contar los duplicados con el guion y apuntar las dos cosas en la nota de KB.
  _Requisitos: CE-001 a CE-006_
- [x] T056 **Cierre:** la nota de KB enlaza a `specs/086-contactos-y-pendientes/`, y el estado de la spec se pone al día.
  _Requisitos: §IX_
- [x] T057 **Un guion de commits por fase** en `.claude/commits/`, cada uno con sus ficheros y sus documentos.
  _Requisitos: —_

---

## Dependencias

- **Fase 2 (parte B):** no depende de nada; T022 espera al PR 81.
- **Fase 3:** depende de la fase 1.
- **Fase 4:** depende de la fase 3 (T025, T027 y T029).
- **Fase 5:** depende de la fase 3 (T029, `reach`). Es independiente de la fase 4.
- **Fase 6:** depende de la fase 3 (T025). Va la última, por su riesgo.
- **Fase 7:** T049 y T050 dependen de T025; el resto, de las fases que documentan.

## En paralelo

- **Fase 2:** todas las pruebas en rojo son `[P]` (T002, T004, T006, T008, T010, T012, T014, T016, T018 y T020), y las parejas de cada pendiente son independientes entre sí.
- **Fase 3:** T023, T024, T026 y T028 a la vez.
- **Fase 4:** T031, T032, T034, T036, T038 y T040 a la vez. La consola (T039 y T041) puede ir con la API simulada mientras se hacen T033, T035 y T037.

## Estrategia

1. **La parte B primero** (fase 2): arreglos pequeños que ya están en el PR 77 y que se fusionan solos.
2. **El MVP de BE-2 son las fases 3 y 4.** Con ellas se acaban los duplicados nuevos, la cita va al contacto elegido y el freno la encuentra.
3. **Después, la fase 5** (el agente) y **la 6** (el worker), cada una con su prueba de aislamiento.
4. **Por último, la fase 7:** duplicados, documentación y staging.

---

## Análisis (`/speckit-analyze`, 2026-11-29)

Hecho a mano sobre `spec.md`, `plan.md` y este `tasks.md`.

- **Cobertura:** los 44 criterios de la spec tienen al menos una tarea; las 57 tareas citan sus requisitos y siguen el formato.
- **Aislamiento:** hay una prueba por garantía tocada, todas en `tests/isolation/`. La garantía 1 en T032; la 7 en T018; la 8 en T032, T044 y T047.
- **Constitución:** sin conflictos. El único punto que la roza, el teléfono no verificado que vincula, es una decisión explícita de Luis y está en Complexity Tracking del plan.
- **Dos cabos cerrados al analizar:**
  - el caso límite de un contacto borrado mientras se crea la cita, que no tenía prueba (ahora en T034);
  - el supuesto de la app, que dejaba abierto si cambia (ahora dice que no, como el plan).
- **Lo que queda para staging:** CE-002 (cien citas sin duplicados), CE-004 (cuánto se tarda en encontrar a alguien) y contar los duplicados (T055).

---

## Notas de implementación (2026-11-29, para la revisión de Luis)

Lo hecho sin aprobaciones intermedias, a petición de Luis. Lo que se decidió al implementar y se aparta de la letra de la spec, el plan o el contrato:

**Parte B**
- **UI-3.** Todas las acciones de Reservas responden `401` sin sesión.
  - Si hay un diálogo abierto, Reservas no saca de la pantalla: avisa con un enlace para iniciar sesión, para no perder lo escrito.
  - Una escritura con la sesión caducada lo dice, con el enlace, y el diálogo sigue abierto.
  - El foco va al título de «Ya no tienes acceso».
- **UI-4.** Las pestañas se coordinan por `BroadcastChannel` y `navigator.locks`, con `localStorage` si no hay locks.
  - Una pestaña que aún no puede sonar no se queda el mensaje.
  - Los 3 s entre sonidos valen entre pestañas, como mejor esfuerzo.
- **UI-5.** Si falla `/console/usage/clients`, las opciones salen del resumen de dinero.
- **CSO-1, más estricto (spec 8.2 enmendada).** Una pasada con la versión de otro agente falla (`version_of_another_agent`) sin llamar al modelo ni al juez.
- **Cuota (8.3).** La lista de canales internos se usa también en las tres pantallas del panel de operador (`usage_overview`, `tenants_health`, `channels_overview`).
- **Sin cambiar.** Otros formateadores con `es-ES` fijo, fuera de Métricas (`home/panel-model.ts`, `money/money-model.ts`, `builder/improve-model.ts`), se quedan como estaban.

**Parte A**
- **Contactos de WhatsApp solo con BSUID.** Se les sigue escribiendo al BSUID (Meta lo acepta, spec 050). Lo que se rechaza es escribir por WhatsApp a un id de Meta de Instagram o Messenger: la fila falla con `no_whatsapp_phone` y no se reintenta.
- **Citas viejas del agente** que guardaron como teléfono el id de Meta o las cifras del BSUID. Ese teléfono se ignora: se usa el guardado del contacto o, si no hay, el aviso queda `no_channel`. El texto de la agenda para `no_channel` dice ahora que el contacto no tiene un teléfono al que escribir.
- **`GET /console/lite/contacts` sin `q`** devuelve los más recientes. Lo pide el barrido de rutas, y sirve a la futura lista. El parámetro de la ficha es `contact_id`, porque el barrido prohíbe `customer_id`. El contrato está al día.
- **El canal de las citas del agente** es el de la conversación solo si está entre los que admite la tabla (`whatsapp`, `phone`, `in_person`). Instagram y Messenger siguen como `whatsapp`. Cerrarlo pide una migración y cambiar el tipo de la consola.
- **Un solo camino para el teléfono** (un flujo por concepto). La consola y el agente pasan por `create_booking`, con `phone_by` en `person` o `agent`.
  - Solo el agente recurre al teléfono de la última cita del propio contacto. Así se cierra el oráculo de enumeración: dar un número y reservar después sin él responde igual, sea libre o de otro.
  - `phone_kept_on_booking` nunca llega al modelo.
- **La palabra en la consola es «reserva»**, así que el enlace de la Bandeja es «Crear reserva».
- **Una llegada sin cita que no cabe** va a la lista de espera, y ahí un contacto sin teléfono tiene que dar uno (2.4).
- **Contactos duplicados de antes.** Si el contacto de la agenda es más antiguo que el de WhatsApp, el siguiente mensaje cae en el de la agenda (1.3). Abre conversación allí, y el agente empieza sin esa memoria porque el hilo va por canal y persona.
- **Sin cambiar.** Los que llaman a `upsert_customer` solo con identificador (difusiones, envío directo, cobranza, revisiones de pago) siguen comparándolo tal cual.
- **La app Auphere Customers** no cambia. Se regeneraron su OpenAPI y sus datos de demostración, que ya no compilaban sin los campos nuevos.

**La revisión final** (puertas de UI y `/cso` sobre las fases 3 a 6) encontró cuatro fallos. Se arreglaron todos, cada uno con su prueba vista en rojo:
- **ALTO, Quédate.** Enlazar con una cuenta de anfitrión tomaba como prueba el teléfono del contacto, que ahora puede ser uno dictado. Quédate, y las conversiones que se mandan a Meta, solo se fían del teléfono que dio Meta (`verified_phone`): un teléfono con `phone_by` no cuenta como prueba.
- **MEDIO, el agente.** Ignora un teléfono dictado si el contacto ya tiene uno al que escribir: los avisos no se pueden desviar a otro número.
- **MEDIO, contactos con BSUID.** Un contacto de WhatsApp conocido por su BSUID no recibe un teléfono escrito: así no se desvía su conversación. Tampoco se le pide, ni en la API ni en la consola. Sin un teléfono escrito en la cita, no recibe recordatorio de Reservas (el envío solo sabe escribir a teléfonos).
- **BAJO.** El guion de duplicados corre en transacciones de solo lectura.

La interfaz se ajustó también:
- la lista cuelga del campo y cabe a 360 px;
- la opción señalada lleva un anillo, no solo color;
- «Crear reserva» abre enseguida;
- los errores de sesión y de permiso de la búsqueda se dicen;
- elegir un contacto se anuncia.

**Sin hacer:**
- T022, a la espera del PR 81;
- T055, staging: necesita el despliegue después de fusionar en `develop`;
- el recorrido en un navegador de verdad, porque las pantallas piden una sesión y un backend vivos.
