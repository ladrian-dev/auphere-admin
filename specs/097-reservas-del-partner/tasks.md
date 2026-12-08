---

description: "Tareas de la spec 097: el partner deja las reservas del cliente listas"
---

# Tareas: el partner deja las reservas del cliente listas

**Entrada**: `specs/097-reservas-del-partner/` (spec, plan, research, data-model, contracts y quickstart).

**Pruebas**: obligatorias (constitución §VII). Cada bloque de pruebas se escribe y se ve en rojo antes de implementar.

**Organización**: por historia de la spec. H1 es el equipo, H2 los ajustes, H3 el calendario por enlace y H4 la tarjeta del agente.

## Reglas de este repo *(constitución)*

- Cada tarea cita sus requisitos (`_Requisitos: N.m_`).
- Cada tarea entregada se anota: `Entregado: PR #NNN (rama), fusionado YYYY-MM-DD`.
- **Test primero:** se escribe, se ve en rojo, y solo entonces se implementa. Un test que hace `skip` no cubre nada.
- **Aislamiento:** la garantía 1 tiene su tarea en `tests/isolation/` (T008). Bloquea el merge.
- **Base propia para pytest:** `NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_097`, con su propio Redis. Nunca la base compartida `nexus`, y nunca dos suites a la vez sobre la misma base.
- **Acciones del navegador:** toda llamada va por `settleAction`. Las acciones inyectadas por props se envuelven donde se llaman: la regla de lint no las ve.

**Rutas:**
- API: `apps/api/src/nexus_api/` y `apps/api/tests/`;
- consola: `apps/console/src/`;
- app móvil: `apps/mobile/`, solo su esquema generado.

---

## Fase 1: Preparación

- [ ] T001 Dejar el entorno listo en el worktree:
  - `cd apps/api && uv sync --extra dev`;
  - `pnpm install --frozen-lockfile` en la raíz;
  - una base de pruebas propia, `nexus_test_097`, migrada hasta `0250_client_partner_move`.

  Antes de tocar nada, comprobar que pasan estas suites:
  - `tests/integration/reservas/test_calendario_por_profesional.py`;
  - `tests/integration/reservas/test_api_services.py`;
  - `tests/integration/reservas/test_api_capacity.py`;
  - `tests/integration/reservas/test_api_templates.py`;
  - `tests/integration/test_channel_signup_links.py`;
  - `tests/isolation/test_lite_route_scope.py`;
  - `tests/isolation/test_console_scope.py`;
  - en la consola, `components/reservas/settings/__tests__/`.

  _Requisitos: —_

---

## Fase 2: Base (bloquea todas las historias)

**Propósito:** el enlace sabe ser de calendario, y lo que hacen las rutas lite pasa a funciones que reciben el cliente y el actor.

- [ ] T002 Pruebas en rojo de la migración y del modelo, en `apps/api/tests/integration/test_097_calendar_signup_links_schema.py`:
  - un enlace `calendar` exige `staff_id` y prohíbe `agent_id`;
  - uno de canal prohíbe `staff_id`;
  - la FK compuesta rechaza el profesional de otro cliente;
  - solo cabe un enlace vivo por profesional;
  - `mode = 'google_calendar'` solo vale con `channel = 'calendar'`.

  _Requisitos: 7.1, 7.2, 13.1_
- [ ] T003 Escribir `apps/api/alembic/versions/0251_calendar_signup_links.py` y ampliar `db/models/channel_signup_link.py` con `staff_id`, el canal y el modo nuevos, como dice data-model.md. Incluir la vuelta atrás. T002 en verde. Comprobar `alembic upgrade head` y `downgrade -1` sobre `nexus_test_097`.
  _Requisitos: 7.1, 7.2, 13.1_
- [ ] T004 Pruebas en rojo de `services/channel_signup_links.py`, en `apps/api/tests/integration/test_097_calendar_links_service.py`:
  - crear un enlace de calendario anula el vivo y los caducados del mismo profesional, y no toca los de canales;
  - crear uno de canal no toca los de calendario;
  - `recent_links` de WhatsApp no trae los de calendario;
  - `consume_staff_link` y `revoke_staff_links` solo tocan el profesional dado.

  _Requisitos: 7.2, 2.3_
- [ ] T005 Implementar en `services/channel_signup_links.py`:
  - el mint de calendario (`channel='calendar'`, `mode='google_calendar'`, `staff_id`, dirección `{console}/connect/calendar/{token}`);
  - `recent_links` por canal;
  - `consume_staff_link` y `revoke_staff_links`.

  T004 en verde, y `test_channel_signup_links.py` sigue en verde.
  _Requisitos: 7.1, 7.2, 2.3_
- [ ] T006 Pruebas en rojo de `services/reservations/configure.py`, en `apps/api/tests/unit/test_097_configure.py` y en integración donde haga falta base. Lo que comprueban:
  - desconectar y archivar auditan con el actor que se les pasa (`console:<correo>` o `client:<correo>`);
  - las claves de reintento y del freno de «refrescar» ya no llevan `lite:`;
  - archivar anula el enlace vivo del profesional.

  _Requisitos: 2.3, 9.1, 10.1, 10.2_
- [ ] T007 Sacar de `api/console/lite/reservas.py` a `services/reservations/configure.py` lo de ajustes, equipo, bloqueos, plantillas y calendario (conectar, desconectar, elegir y refrescar).
  - Las funciones reciben la sesión, el cliente, el contexto de Reservas y un actor: la cadena de auditoría, el `core.Actor` y el `FichaActor`.
  - La auditoría del calendario (`_calendar_audit`) pasa al servicio.
  - Las rutas lite llaman a `configure.*` sin cambiar su contrato.
  - T006 en verde, y siguen en verde todas las suites de `tests/integration/reservas/` que tocan rutas lite, y `test_lite_route_scope.py`.

  _Requisitos: 1.4, 9.1, 10.1_

**Punto de control:** las rutas lite se comportan igual que antes, y el enlace ya puede ser de calendario.

---

## Fase 2b: Las puertas de la constitución

- [ ] T008 Prueba de aislamiento de la garantía 1, en `apps/api/tests/isolation/test_097_reservas_partner_scope.py`. Se escribe ahora, en rojo, y cada parte se pone en verde con su historia:
  - (a) un profesional, bloqueo o enlace de otro cliente da el mismo 404 que uno inventado en toda ruta nueva de `/console/clients/{ref}/reservas/*` (H1, H2 y H3);
  - (b) el token de un enlace del cliente A no lee ni cambia nada del cliente B, en `GET /{token}`, `calendar/start`, `calendar/refresh` y `PUT calendar` (H3);
  - (c) un enlace usado, anulado o caducado no llama a la pasarela del proveedor: un doble que cuenta las llamadas (H3);
  - (d) la base rechaza un enlace a un profesional de otro cliente (FK compuesta). Esta parte se escribe con T002, antes de T003, y se pone en verde con T003;
  - (e) la ruta lite nueva `calendar/link` da 403 al partner, y las del partner dan 403 a la persona del cliente.

  En rojo bloquea el merge.
  _Requisitos: 13.1, 13.2, 13.3, 13.4_
- **Licencias:** ninguna dependencia nueva (plan.md). No hay tarea.
- **Medidor:** nada gasta modelo, reloj ni herramienta de pago (plan.md). No hay tarea.

**Punto de control:** las puertas tienen dueño.

---

## Fase 3: H1, el equipo y quién hace cada servicio (P1) 🎯 MVP

**Objetivo:** el partner da de alta profesionales con horario y elige quién hace cada servicio.

**Prueba independiente:** con Reservas encendido en modo servicios, el partner da de alta un profesional y lo asigna a un servicio. El cliente lo ve igual y el agente encuentra huecos.

### Pruebas (en rojo antes de implementar)

- [ ] T009 [US1] Integración de las rutas de equipo del partner, en `apps/api/tests/integration/reservas/test_097_partner_equipo.py`:
  - crear con `Idempotency-Key`: la misma respuesta y un solo profesional;
  - editar;
  - archivar: 409 `live_reservations` con el número; si no, desconecta, revoca y anula el enlace;
  - el analista recibe 403;
  - Reservas apagado da 409 `not_configured`, y modo mesas 409 `wrong_mode`;
  - la auditoría lleva `console:<correo>`;
  - la lite ve lo que creó el partner;
  - un servicio de Negocio con un profesional archivado o de otro cliente da 422 con el campo.

  _Requisitos: 1.3, 2.1, 2.2, 2.3, 2.4, 3.3, 10.1_
- [ ] T010 [P] [US1] Añadir a `apps/api/tests/isolation/test_console_scope.py` (`_minimal_body`) los cuerpos mínimos de `POST /staff`, `PATCH /staff/{id}` y `POST /staff/{id}/archive`. Comprobar que el barrido C8 no ve datos de clientes finales en `GET /staff`. El correo del profesional va en `ALLOWED_FIELDS_BY_SCHEMA` solo si el barrido lo marca, con su razón (spec 11.4).
  _Requisitos: 11.1, 11.4, 13.1, CE-004_
- [ ] T011 [P] [US1] Vitest de las piezas con acciones inyectadas, en `apps/console/src/components/reservas/settings/__tests__/actions-context.test.tsx`:
  - `ServicesSettings` (la parte de equipo) llama a las acciones que recibe y no importa las de la lite;
  - sin la acción de escribir, no ofrece botones.

  _Requisitos: 1.3, 1.4_
- [ ] T012 [P] [US1] Vitest de la sección Equipo de Negocio, en `apps/console/src/components/business/sections/__tests__/reservas-sections.test.tsx`:
  - con Reservas apagado: el aviso dice dónde se enciende y quién puede;
  - vacía: «Añadir profesional» y por qué hace falta;
  - el analista no ve controles;
  - en modo mesas no sale.

  _Requisitos: 1.1, 1.2, 1.3, 5.3_
- [ ] T013 [P] [US1] Vitest de «Quién lo hace», en `apps/console/src/components/business/sections/__tests__/services-section.test.tsx`:
  - elegir todo el equipo o una lista;
  - los avisos `no_staff` y `does_not_fit` con el texto del cliente;
  - se guarda igual;
  - el cuerpo enviado lleva `staff`.

  _Requisitos: 3.1, 3.2_

### Implementación

- [ ] T014 [US1] Crear `apps/api/src/nexus_api/api/console/reservas.py`:
  - el router de `/clients/{ref}/reservas`, con `READ = client_scope("clients:read")` y `WRITE = client_scope("clients:write")`;
  - las rutas de equipo de contracts/partner-reservas.md;
  - montarlo junto a los demás routers de la consola.

  T009 en verde, y T008 (a) para el equipo.
  _Requisitos: 1.3, 2.1, 2.2, 2.3, 2.4_
- [ ] T015 [US1] Crear `apps/console/src/components/reservas/settings/actions-context.tsx`, con el tipo `ReservasSettingsActions`: cada acción es opcional, y si falta, no se ofrece.
  - Pasar `services-settings.tsx` a leer sus acciones del contexto.
  - La consola del cliente (`app/(console)/reservas/*`) inyecta las de la lite.
  - Envolver cada llamada en `settleAction`.
  - T011 en verde, y las pruebas actuales de `components/reservas/settings/__tests__/` siguen en verde.

  _Requisitos: 1.4_
- [ ] T016 [US1] Construir las acciones del partner y la sección Equipo:
  - en `lib/backend`, las llamadas del partner a `/console/clients/{ref}/reservas/*`;
  - `app/(console)/clients/[ref]/business/reservas-actions.ts` (`"use server"`);
  - en `app/(console)/clients/[ref]/business/page.tsx`, cargar ajustes y equipo si Reservas está encendido;
  - en `components/business/sections/business-sections.tsx`, la sección Equipo, que monta las piezas con el contexto de datos y las acciones del partner.

  T012 en verde.
  _Requisitos: 1.1, 1.2, 1.3, 1.5, 2.1_
- [ ] T017 [US1] Añadir «Quién lo hace» y los avisos en `components/business/sections/services-section.tsx`, y `staff` en el `serviceBody` de `app/(console)/clients/[ref]/business/actions.ts`. Si la API de Negocio no rechaza ya un profesional archivado o de otro cliente, rechazarlo en `api/console/business.py`. T013 y la parte de T009 sobre servicios en verde.
  _Requisitos: 3.1, 3.2, 3.3_
- [ ] T018 [US1] Escribir los textos nuevos de Equipo y de «Quién lo hace» en `i18n/lanes/`, en es y en, sin claves que falten.
  _Requisitos: 1.2, 3.2_

**Punto de control:** H1 entrega sola. El partner deja el equipo listo y el agente da huecos.

---

## Fase 4: H2, los ajustes de Reservas (P1)

**Objetivo:** el partner ajusta recordatorios, lista de espera, confirmación y antelación. En modo mesas, también capacidad, turnos y bloqueos. Ve el estado de las plantillas.

**Prueba independiente:** el partner cambia la hora del recordatorio y el cliente la ve cambiada. En modo mesas, fija la capacidad y el agente ofrece mesas.

### Pruebas (en rojo antes de implementar)

- [ ] T019 [US2] Integración de los ajustes del partner, en `apps/api/tests/integration/reservas/test_097_partner_ajustes.py`:
  - `PATCH /settings`: sin `If-Match` da 428; con una versión vieja, 412 `stale` con la versión; fuera de rango, 422 con el campo; `mode` y `capacity_kind` dan 422;
  - lo cambiado se ve en el `GET` de la lite;
  - en modo mesas, los bloqueos (crear con reintento y quitar);
  - `GET /templates` trae solo las plantillas de Reservas, y sin número de Meta lo dice.

  _Requisitos: 1.5, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 6.1, 6.2_
- [ ] T020 [P] [US2] Añadir a `test_console_scope.py` los cuerpos mínimos de `PATCH /settings`, `POST /blocks` y `POST /blocks/{id}/remove`.
  _Requisitos: 13.1_
- [ ] T021 [P] [US2] Vitest de las piezas de ajustes con acciones inyectadas, en `components/reservas/settings/__tests__/`:
  - `shared-sections` (recordatorios, lista de espera y antelación), `capacity-settings` y `reservas-templates`;
  - un 412 dice «alguien lo cambió», ofrece recargar y no pierde lo escrito.

  _Requisitos: 4.3, 5.1, 5.2, 6.1_
- [ ] T022 [P] [US2] Vitest de la sección Reservas de Negocio, en `reservas-sections.test.tsx`: en modo servicios y en modo mesas, y en solo lectura.
  _Requisitos: 1.3, 5.3_

### Implementación

- [ ] T023 [US2] Añadir a `api/console/reservas.py` las rutas de ajustes (con `If-Match` obligatorio), bloqueos y plantillas, sobre `configure.*`. T019 en verde, y T008 (a) para los bloqueos.
  _Requisitos: 4.1, 4.2, 4.3, 5.1, 5.2, 6.1, 6.2_
- [ ] T024 [US2] Pasar a leer sus acciones del contexto `shared-sections.tsx`, `capacity-settings.tsx`, `hours-editor.tsx` (si edita el horario del profesional) y `reservas-templates.tsx`. La lite sigue inyectando las suyas. Envolver en `settleAction`. T021 en verde.
  _Requisitos: 1.4, 4.3_
- [ ] T025 [US2] Construir la sección Reservas de Negocio, con sus acciones del partner y sus textos en es y en. T022 en verde.
  _Requisitos: 1.1, 4.1, 5.1, 5.3, 6.1_

**Punto de control:** H1 y H2 juntas dejan un cliente listo para dar citas sin que entre.

---

## Fase 5: H3, el calendario por un enlace que se manda (P2)

**Objetivo:** el partner y el cliente mandan un enlace de 7 días y un uso. El profesional conecta su Google en su página. El partner puede desconectar.

**Prueba independiente:** el partner crea el enlace; abierto sin sesión, conecta una cuenta y la fila dice cuál. Abierto otra vez, dice que se usó.

### Pruebas (en rojo antes de implementar)

- [ ] T026 [US3] Integración del enlace desde las consolas, en `apps/api/tests/integration/reservas/test_097_calendar_link.py`:
  - `POST calendar/link` del partner y de la lite: 201 con la dirección y la caducidad; un solo enlace vivo, y el anterior queda anulado;
  - con la fila `connected`, 409 `calendar_already_connected`; con `needs_reauth` o `error`, sí se crea; sin proveedor, 409 `calendar_unavailable`;
  - `DELETE calendar/link` anula; pedir y anular quedan en la auditoría con quién lo hizo;
  - `POST calendar/refresh` del partner da el estado sin la lista de calendarios;
  - `DELETE calendar` del partner hace lo mismo que el `PUT null` de la lite: el ocupado deja de bloquear, la fila pasa a desconectando y la auditoría lleva `console:<correo>` y la cuenta;
  - el partner no tiene la lista de calendarios (`GET .../calendars` da 404) ni el `PUT` de elegir (`PUT .../calendar` da 405);
  - `connect` de la lite con `share: true` da 422 `use_calendar_link`; sin `share`, sigue igual.

  _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 9.1, 9.3, 10.2, 11.2, 11.3_
- [ ] T027 [US3] Integración de la página pública, en `apps/api/tests/integration/reservas/test_097_calendar_link_public.py`:
  - `GET /{token}` de calendario no cae a WhatsApp y no da la cuenta antes de conectar;
  - `calendar/start` crea la autorización con la vuelta a `/connect/calendar?vuelta=1` y audita con `link:{id}`;
  - `calendar/refresh`: con `connected`, deja el enlace usado y audita `calendar_link_used` con la cuenta; con `needs_calendar`, trae los calendarios;
  - `PUT calendar`: deja el enlace usado; 409 `calendar_in_use` y 422 `unknown_calendar`;
  - con la fila en `needs_reauth`, reconectar por el enlace conserva el calendario elegido (043, 12.7) y deja el enlace usado;
  - usado, anulado o caducado dan 410 sin llamar a la pasarela;
  - sin la credencial de servicio, 401; más de 10 por minuto, 429;
  - un token que no existe no enseña nada del negocio.

  _Requisitos: 7.4, 8.1, 8.2, 8.3, 8.4, 8.5, 8.7, 10.2, 13.3_
- [ ] T028 [US3] Integración de lo que pasa fuera de la página, en `test_097_calendar_link_public.py`:
  - la pasada del worker (`sync_tenant`) deja el enlace usado cuando el profesional autorizó y no volvió;
  - la vuelta atrás de una hora deja el enlace vigente;
  - mover el cliente de partner anula los enlaces de calendario;
  - la lista de enlaces de WhatsApp del partner no los enseña.

  _Requisitos: 8.6, 7.2, 2.3_
- [ ] T029 [P] [US3] Vitest de `staff-calendars.tsx`, en `components/reservas/settings/__tests__/staff-calendars.test.tsx`:
  - **variante del partner:** «Enviar enlace», «Enlace enviado · caduca en N días», «Anular», «Copiar de nuevo» y desconectar con confirmación (nombre y cuenta); sin «Ir a Google» ni «Elegir calendario»;
  - **variante del cliente:** «Copiar enlace» da el enlace de 7 días con su caducidad, e «Ir a Google» sigue.

  _Requisitos: 7.3, 7.5, 9.2, 9.3, 10.3_
- [ ] T030 [P] [US3] Vitest de la página del profesional, en `apps/console/src/app/connect/calendar/__tests__/`:
  - `route.ts` pone la cookie con la forma del token y redirige con 303;
  - la página enseña cada estado de contracts/calendar-link.md (vigente, vuelta, elegir, listo, ya conectado, usado, anulado, caducado, no disponible y desconocido);
  - `/connect/calendar` sigue siendo pública (`proxy-public-routes.test.ts`).

  _Requisitos: 8.1, 8.3, 8.4, 8.5_
- [ ] T031 [P] [US3] Añadir a `test_console_scope.py` los cuerpos mínimos de `POST calendar/link`, `DELETE calendar/link`, `DELETE calendar` y `POST calendar/refresh`. Comprobar que ninguna respuesta del partner trae la identidad del proveedor.
  _Requisitos: 11.2, 13.1_

### Implementación

- [ ] T032 [US3] En la API:
  - las rutas de calendario del partner, en `api/console/reservas.py`;
  - `POST calendar/link` de la lite, y `connect` con `share` que da 422;
  - `CalendarStatus` gana el enlace vivo (`expires_at`, `created_by`).

  T026 en verde, T008 (a) para los enlaces y T008 (e).
  _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 9.1, 9.3, 10.2_
- [ ] T033 [US3] En `api/console/channel_signup.py`:
  - la rama de calendario de `link_info`;
  - `calendar/start`, `calendar/refresh` y `PUT calendar`, bajo `tenant_scoped_session(link.tenant_id)`, con el enlace bloqueado y el límite por token.

  T027 en verde.
  _Requisitos: 8.1, 8.2, 8.3, 8.4, 8.5, 8.7, 13.2, 13.3_
- [ ] T034 [US3] En `services/reservations/calendar_sync.py`, consumir el enlace vivo del profesional al pasar a conectado con calendario. Comprobar que `services/client_ownership.py` (`_live_signups`) anula también los de calendario. `api/console/whatsapp.py` pide la lista de enlaces con su canal. T028 en verde.
  _Requisitos: 8.4, 8.6, 2.3_
- [ ] T035 [US3] En la consola:
  - `staff-calendars.tsx` con el enlace de 7 días, «Anular» y «Copiar de nuevo»;
  - «Ir a Google» y «Elegir calendario», solo si se inyectan;
  - desconectar con confirmación;
  - las acciones del partner y la de la lite para el enlace nuevo;
  - textos en es y en.

  T029 en verde.
  _Requisitos: 7.3, 7.5, 9.2, 9.3, 10.3_
- [ ] T036 [US3] La página del profesional:
  - `app/connect/calendar/[token]/route.ts`;
  - `app/connect/calendar/page.tsx` y `actions.ts`;
  - las tres llamadas públicas en `lib/backend.ts`;
  - textos en es y en.

  T030 en verde, y T008 (b) y (c) en verde.
  _Requisitos: 8.1, 8.2, 8.3, 8.4, 8.5, 13.2, 13.3_
- [ ] T037 [US3] Regenerar el esquema de la app: `uv run python scripts/export_openapi.py` y `pnpm --dir apps/mobile gen`. Después, `./scripts/verify.sh mobile` en verde.
  _Requisitos: 7.5_
- [ ] T038 [US3] La app enseña la cuenta conectada en la fila del profesional. La API ya la manda en `CalendarStatus.account`; hoy la app solo lee el estado.
  - Primero la prueba, en rojo, de `calendarText` con la cuenta (en `apps/mobile`, con `await` en `fireEvent` si hace falta pintar).
  - `Pro` gana la cuenta en `apps/mobile/src/api/reservas.ts`, y `calendarText` de `features/reservas/format.ts` la añade.
  - Textos en es y en, y `./scripts/verify.sh mobile` en verde. Sale por OTA.

  _Requisitos: 10.3_

**Punto de control:** H3 entrega sobre H1. Un profesional conecta desde un enlace de días antes, el partner puede desconectar, y el dueño ve la cuenta en las dos consolas y en la app.

---

## Fase 6: H4, la tarjeta del agente lleva a lo que falta (P3)

- [ ] T039 [US4] Vitest de `components/builder/agenda-model.ts`, en `components/builder/__tests__/agenda-model.test.ts`:
  - `no_staff` enlaza a Negocio › Equipo, y `no_capacity` a Negocio › Reservas;
  - ya no dice que lo completa el cliente.

  _Requisitos: 12.1_
- [ ] T040 [US4] Implementar `reasonLink` y los textos de `i18n/lanes/agenda.ts`, sin tocar la consola del cliente ni la app. T039 en verde.
  _Requisitos: 12.1, 12.2_

---

## Fase 7: Cierre

- [ ] T041 Enmendar la spec 043 (requisitos 9.2, 12.2, 12.8 y 12.9) y la decisión 24 del plan de la 048, con fecha y enlace a esta spec.
  _Requisitos: 14.1, 14.2_
- [ ] T042 [P] Contar en los documentos lo que cambió:
  - en `docs/reservas.md`, el enlace del calendario, el estado de la fila y la auditoría;
  - en `docs/canales.md`, el destino de calendario del enlace del dueño;
  - en `docs/console.md`, Equipo y Reservas en Negocio y el permiso.

  _Requisitos: 14.3_
- [ ] T043 Correr `./scripts/verify.sh` entero (lint, py, js y mobile), con el `next build` de la consola. Lo que falle se arregla aquí.
  _Requisitos: —_
- [ ] T044 Pasar las puertas de UI en el navegador sobre Negocio (Equipo y Reservas) y `/connect/calendar`:
  - los cinco estados;
  - WCAG 2.2 AA con axe;
  - 360 px, zoom al 200 % y textos largos;
  - los tokens de diseño.

  _Requisitos: 1.1, 8.1_
- [ ] T045 Pasar `/cso` sobre el diff: las rutas públicas nuevas, el token, los permisos del partner y lo que devuelve cada respuesta.
  _Requisitos: 11.1, 11.2, 11.3, 13.1_
- [ ] T046 Hacer a mano la prueba de quickstart.md en staging, con una cuenta de Google de prueba, después de desplegar. Necesita a Luis o una cuenta de prueba suya.
  _Requisitos: CE-001, CE-002, CE-003, CE-005_
- [ ] T047 Proponer a Luis la respuesta del ticket AU-7. No tocar el panel sin su sí.
  _Requisitos: —_

---

## Dependencias y orden

- **Fase 1 → Fase 2:** la base bloquea todas las historias. T003 va antes que T005, y T007 antes que las rutas del partner.
- **T008:** la parte (d) se escribe con T002, antes de T003. El resto se escribe antes de H1 y se pone en verde por partes: (a) con T014, T023 y T032; (b) y (c) con T036; (e) con T032.
- **H1 y H2** son independientes en lo que entregan, pero comparten `api/console/reservas.py` y `business-sections.tsx`: van una detrás de otra, no a la vez.
- **H3** va después de H1: sus rutas entran en el router que crea T014, y su fila usa el contexto de acciones (T015) y las acciones del partner y la sección Equipo (T016). De H2 no necesita nada.
- **H4** es independiente: puede ir en cualquier momento después de la Fase 2.
- **El cierre** va al final. T046 necesita el despliegue en staging, y la rama de los tickets AU fusionada antes.

## En paralelo

- Dentro de cada historia van en paralelo las pruebas marcadas `[P]`, porque son archivos distintos.
- H4 (T039 y T040) puede ir en paralelo con H2 o H3.
- T042 (documentos) puede ir en paralelo con T043.

## Estrategia

1. **MVP = Fase 2 + H1:** el partner deja el equipo listo, que es lo que más bloquea al agente.
2. **H2** completa lo que el cliente ya no tiene que entrar a hacer.
3. **H3** cambia el enlace del calendario de las dos consolas. Es lo que más superficie toca, y va con su `/cso`.
4. **H4** y el cierre.
