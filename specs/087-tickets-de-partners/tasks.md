# Tareas: tickets de partners, de la consola al panel

**Entrada:** [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/support-api.md](contracts/support-api.md) y [quickstart.md](quickstart.md).

**Pruebas:** no son opcionales (constitución §VII). Cada prueba se escribe, se ve en rojo y solo entonces se implementa. Ningún `skip`.

**Orden:** las fases son las del plan. Todo va en una entrega (D8), pero cada fase deja algo probado. Las historias 1–3 son el MVP; dependen de la fase 2.

**Al probar:** solo las pruebas de lo tocado, más `./scripts/verify.sh lint`; en la consola y el panel, vitest de lo tocado, `tsc`, eslint y `next build`. La base es propia (`nexus_test_087`, Redis 13) y nunca se comparte con otra sesión. Las suites completas, al final.

## Formato

`- [ ] T### [P] [US#] Qué y dónde`, con `_Requisitos: N.m_` debajo.
- `[P]`: se puede hacer en paralelo (otros ficheros, sin depender de una tarea abierta).
- `[US#]`: la historia de la spec (US1 a US8).

---

## Fase 1 — Preparación

- [x] T001 Preparar la base propia `nexus_test_087` en la migración `0245_schedules` (`alembic upgrade head`) con `NEXUS_REDIS_URL=redis://localhost:6379/13`. Después, `uv sync --extra dev` en `apps/api` y en `apps/worker`, y `pnpm install` en la raíz del worktree.
  _Requisitos: —_
- [x] T002 [P] **Pillow en la API.** `pillow==13.0.0` en `apps/api/pyproject.toml` y `uv lock`. Licencia MIT-CMU, citada en `research.md` R1. Comprobar que la imagen de la API se construye: es una rueda binaria para linux/amd64 y arm64. **Los cuatro paquetes que dependen de `nexus-api` por ruta** (`apps/worker`, `apps/mcp`, `apps/channels` y `apps/qa-langgraph-server`) heredan la dependencia: `uv lock` en cada uno, para que CI, que instala desde `uv.lock`, no difiera de la imagen.
  **Hecho (2026-12-01):** relockeados `api`, `worker` y `channels` (solo entra Pillow). Los locks de `mcp` y `qa-langgraph-server` ya estaban desfasados antes de esta spec (les faltaban `pgvector`, `stripe` y `anthropic`); rehacerlos arrastraba decenas de cambios ajenos, así que se dejan como estaban. CI exporta con `--frozen` desde los cuatro y Pillow llega por el de la API.
  _Requisitos: 2.3_
- [x] T003 [P] **snapDOM y konva en la consola.** `@zumer/snapdom@3.7.6` y `konva@10.9.1`, versiones exactas, en `apps/console/package.json` con `pnpm add --save-exact`. Licencias MIT citadas en R1. Comprobar que `pnpm-lock.yaml` no mueve otras dependencias; recuerda que un lockfile único ya rompió el typecheck de otro paquete.
  _Requisitos: 3.1, 3.5_

---

## Fase 2 — Cimientos (bloquea a todas las historias)

**Objetivo:** las tablas, la visibilidad en la base, el servicio de estados y SLA, y el almacenamiento que sabe borrar.
**Prueba de la fase:** las pruebas de RLS de la 087 en verde con `SET ROLE nexus_app`; las unitarias de SLA y estados en verde.

- [x] T004 [P] **Pruebas en rojo de RLS**, en `apps/api/tests/isolation/test_087_tickets_rls.py`. Siembra como dueño dos partners A y B y estos tickets:
  - de A, visible;
  - de A, oculto (`partner_visible=false`);
  - interno (`partner_id` NULL);
  - de B.

  Cada ticket lleva un mensaje, un adjunto, un evento, una lectura y una nota interna; además, una imagen en espera de A y otra de B. Con `SET ROLE nexus_app` y el GUC de A:
  - `tickets`, `ticket_messages`, `ticket_attachments`, `ticket_events` y `ticket_reads` solo devuelven lo del ticket visible de A;
  - `ticket_internal_notes` devuelve **cero** filas siempre;
  - `ticket_uploads` solo devuelve la de A;
  - un `INSERT` en `ticket_messages` sobre el ticket oculto, el interno o el de B falla por la política;
  - un `UPDATE tickets SET partner_visible=true` sobre el oculto no lo alcanza.

  Con `app.is_admin='true'` se ve todo. Mismo patrón que `test_24_partner_wallet_rls.py`.
  _Requisitos: 12.1, 12.2, 12.3, 12.4_
- [x] T005 [P] Añadir `ticket_messages`, `ticket_internal_notes`, `ticket_attachments`, `ticket_uploads` y `ticket_reads` a `PARTNER_FORCE_TABLES` en `apps/api/tests/isolation/test_21_rls_covers_every_tenant_table.py:89`; `test_24…::test_force_rls_catalog_matches_architect_tables` las comprobará.
  _Requisitos: 12.1_
- [x] T006 **Migración** `apps/api/alembic/versions/0246_support_tickets_v2.py` (revisión `0246_support_tickets_v2`, baja de `0245_schedules`), exactamente como `data-model.md`.

  **Prueba en rojo primero, con filas de verdad**, en `apps/api/tests/integration/test_087_migration_f4_rows.py`. Producción tiene filas de F4 y el paso de migración del despliegue bloquea. La prueba:
  - baja a `0245_schedules`;
  - siembra con SQL de F4 tickets `open`, `pending` y `closed` (`help` y `capability`), con sus `ticket_events` (`from_status`/`to_status` en `open|pending|closed`);
  - sube a `0246`;
  - comprueba la traducción de tickets **y de eventos**;
  - baja otra vez.

  La migración:
  - **`tickets`.**
    - `partner_id` NULL.
    - Columnas nuevas con sus CHECK:
      - `kind` en `bug|idea|question|task`;
      - `title` 1–120 y `body` 1–5000;
      - `source` en `console|companion|panel`;
      - `impact` solo con `kind='bug'`;
      - `priority` en `low|normal|high|urgent`, por defecto `normal`;
      - `labels` hasta 10 de 1–32;
      - `partner_visible`, con `CHECK (partner_id IS NOT NULL OR NOT partner_visible)`;
      - `shipped_url` solo con `status='shipped'` y `https://`.
    - El CHECK de `status` pasa a la unión de R5 y su `DEFAULT 'open'` de 0099 pasa a `'new'`. `category` y `need` NULL.
    - Índices de `data-model.md`.
    - Las filas de F4 se migran: `help→question`, `capability→idea`; `open→new`, `pending→in_progress`, `closed→closed`. `title` es la primera línea de `need` (120) y `body` es `need`. `source='companion'`, `partner_visible=true`, y `closed_at`, `status_changed_at` y `last_activity_at` salen de `updated_at`.
  - **Política.** `tickets_partner_isolation` se sustituye por `partner_id = GUC AND partner_visible` (USING y WITH CHECK).
  - **Tablas nuevas.** Las cinco, cada una con ENABLE, FORCE, GRANT a `nexus_app` y `<t>_admin_unscoped`:
    - hijas con `EXISTS (SELECT 1 FROM tickets t WHERE t.id = <t>.ticket_id)`;
    - `ticket_internal_notes` **sin** política de partner;
    - `ticket_uploads` con `partner_id = GUC`.
  - **`ticket_messages`.** UNIQUE `(id, ticket_id)`, y FK compuesta de `ticket_attachments` `(message_id, ticket_id)`.
  - **`ticket_events`.** `partner_id` y `to_status` NULL; `kind` con la lista nueva; `data` jsonb y `actor_name`. Su política pasa a la del padre. **Sus filas de F4 se traducen igual** (`open→new`, `pending→in_progress`) antes de poner los CHECK nuevos de `from_status`/`to_status`.
  - **Vocabulario.** El de auditoría de `data-model.md` (patrón `ON CONFLICT` de 0099), y `ticket.open` sin `{category}`.
  - **`downgrade`.** Simétrico. Las filas nuevas sin partner se borran; se avisa en el docstring.
  - **Las siembras de F4 en otras pruebas** pasan a la forma nueva: `test_24_partner_wallet_rls.py` (hacia la línea 476) y `test_companion_pilot_guarantees.py`.
  - **Ver T004 y la prueba de la migración en verde.**
  _Requisitos: 5.1, 5.2, 9.2, 11.3, 12.1, 12.2, 12.3, 12.4_
- [x] T007 **Modelos**, en `apps/api/src/nexus_api/db/models/support_ticket.py`:
  - `SupportTicket` con las columnas nuevas;
  - `SupportTicketEvent` ampliado;
  - `TicketMessage`, `TicketInternalNote`, `TicketAttachment`, `TicketUpload` y `TicketRead`;
  - constantes de tipos, estados, prioridades, orígenes e impactos; `STATUS_OPEN` desaparece y su sitio lo toma `STATUS_NEW = "new"`.

  Exportarlos en `db/models/__init__.py`. `mypy --strict` en verde.
  _Requisitos: 5.1, 5.2_
- [x] T008 [P] **Pruebas en rojo del reloj**, en `apps/api/tests/unit/test_087_sla.py`:
  - **`add_business_hours`:**
    - lunes 10:00 + 4 h → lunes 14:00;
    - viernes 16:00 + 4 h → lunes 11:00;
    - sábado + 4 h → lunes 13:00;
    - antes de las 9 empieza a las 9;
    - el cambio de hora de marzo y el de octubre en `Europe/Madrid`;
    - la entrada en UTC y la salida en UTC.
  - **`end_of_next_business_day`:**
    - martes → miércoles 18:00;
    - viernes → lunes 18:00;
    - sábado → lunes 18:00.
  - **`due_for(kind, impact, legacy_sla)`:**
    - bug bloqueante → 4 h;
    - otro bug o una pregunta → siguiente día;
    - idea o tarea → None;
    - `business_hours` → 4 h, `next_business_day` → siguiente día, `best_effort` → None.
  - **`sla_state(ticket, now)`:** `running`, `overdue`, `paused` (espera al partner), `none`.

  _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5_
- [x] T009 Implementar `apps/api/src/nexus_api/services/support_tickets/sla.py` (puro, `zoneinfo`) hasta T008 en verde.
  _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5_
- [x] T010 [P] **Pruebas en rojo de estados**, en `apps/api/tests/unit/test_087_states.py`:
  - qué estados admite cada tipo;
  - `partner_label(kind, status)`: `blocked` → «En curso» y `new` → «Recibido»/«Recibida»;
  - transiciones del partner (`resolve`, `close`, `reopen`, y responder en espera o resuelto → `in_progress`); en un final, error;
  - transiciones del equipo (cualquiera válida para el tipo, nunca desde un final);
  - las del sistema (espera → resuelto, resuelto → cerrado);
  - `is_final`, `is_open`, y qué cambios borran `response_due_at` o fijan `closed_at`.

  _Requisitos: 4.5, 4.6, 4.7, 5.1, 5.2_
- [x] T011 Implementar `apps/api/src/nexus_api/services/support_tickets/states.py` hasta T010 en verde.
  _Requisitos: 4.5, 4.6, 4.7, 5.1, 5.2_
- [x] T012 [P] **El almacenamiento sabe borrar.**
  - Pruebas en rojo en `apps/api/tests/unit/test_087_media_storage.py`: `put_object` y `delete_object` en `InMemoryMediaStorage`; en `S3MediaStorage`, con un cliente doble, borrar dos veces no falla.
  - Después, en `services/media_storage/storage.py`:
    - `put_object(*, key, content, content_type) -> StoredMedia` y `delete_object(key) -> None` en la clase abstracta, en S3 (`asyncio.to_thread`, con la SSE de siempre) y en memoria;
    - re-exportar `set_media_storage` en el `__init__` para las pruebas.

  _Requisitos: 13.1, 13.3_
- [x] T013 [P] **Pruebas en rojo de imágenes**, en `apps/api/tests/unit/test_087_images.py`:
  - PNG, JPEG y WebP válidos salen re-codificados, sin EXIF, con ancho y alto;
  - un SVG, un PDF, un PNG con cabecera falsa, un fichero vacío y uno de más de 5 MB se rechazan con `unsupported_type` o `too_large`;
  - una imagen de más de 40 M píxeles se rechaza;
  - el nombre se sanea (sin rutas ni controles, 120).

  _Requisitos: 2.2, 2.3_
- [x] T014 Implementar `apps/api/src/nexus_api/services/support_tickets/images.py`:
  - Pillow importada solo aquí;
  - `MAX_IMAGE_PIXELS`;
  - bytes mágicos antes de abrir;
  - re-codificar al mismo formato: PNG optimizado, JPEG con calidad 90 y WebP con calidad 90.

  Hasta T013 en verde.
  _Requisitos: 2.2, 2.3_

---

## Fase 3 — Historia 1: el partner cuenta un fallo desde cualquier vista (P1) 🎯 MVP

**Objetivo:** abrir un ticket desde la consola con texto, imágenes pegadas o subidas y contexto, sin correos.
**Prueba independiente:** la de la historia 1 de la spec.

### API

- [x] T015 [P] [US1] **Pruebas en rojo de subidas**, en `apps/api/tests/integration/console/test_087_support_uploads.py`:
  - `POST /console/support/uploads` con una imagen → 201 con su forma;
  - más de 5 MB → 413; SVG o PDF → 415; con el tipo declarado mentiroso → 415;
  - `DELETE` de la propia → 204; la de otra persona del mismo partner → 404;
  - el objeto queda bajo `support/<partner_id>/` en el almacenamiento de memoria.

  _Requisitos: 2.1, 2.2, 2.3_
- [x] T016 [P] [US1] **Pruebas en rojo de abrir**, en `apps/api/tests/integration/console/test_087_support_open.py`:
  - **La variante de consola** crea `AU-n` en `new`, `source=console`, visible, con `title`, `body`, `kind`, `impact`, `client_ref`, dos imágenes ligadas (las imágenes en espera desaparecen) y `context` guardado.
  - **Contexto:** `role`, persona y partner salen de la sesión; un `context.role` enviado da 422.
  - **Plazos:** bug bloqueante → `priority=high` y `response_due_at` a 4 h laborables (con `freezegun`); pregunta → `normal` y siguiente día; idea → sin plazo.
  - **Validación:** `impact` con `kind=idea` → 422; `client_ref` ajeno → 404; `related_ref` ajeno o inexistente → 404.
  - **Imágenes:** una imagen en espera ya usada, o de otra persona → 409; 6 imágenes → 422.
  - **Límite:** 7 seguidas → 429.
  - **Companion:** la variante del Companion (cuerpo de F4) sigue respondiendo 201 con `ticket_ref`, `category`, `topic`, `sla` y `opened_at`, con `source=companion`, `kind` traducido y `title` de la primera línea de `need`.
  - **Sin correos:** ningún correo sale en ninguna de las dos (`send_template` y `send_localized` espiados).
  - **Campana:** no se emite `support.ticket_opened` al partner.
  - **Log:** la línea `console.support.ticket_opened` sale con `partner`.
  - **Auditoría:** `ticket.open` con `target=ticket:AU-n`, y `console.support.ticket_opened` con `target=partner:<id>`.

  _Requisitos: 1.5, 1.8, 1.9, 1.10, 2.2, 7.2, 8.5, 10.3, 10.4, 10.5, 11.1_
- [x] T017 [P] [US1] **Prueba de aislamiento en rojo, la (d) y la (e) del plan**, en `apps/api/tests/isolation/test_087_console_write_fields.py`:
  - un `POST /console/support/tickets` con cualquiera de `priority`, `assignee_operator_id`, `labels`, `due_on`, `partner_visible`, `partner_id`, `tenant_id`, `role`, `user`, `source` o `status` → 422;
  - en `context`, una clave fuera de la lista cerrada → 422;
  - una imagen en espera de otro partner, puesta en `upload_ids` → 409, sin revelar si existe.

  _Requisitos: 1.8, 12.6_
- [x] T018 [US1] **Esquemas**, en `apps/api/src/nexus_api/api/console/schemas_support.py`:
  - `SupportUploadOut`;
  - `ConsoleTicketIn` con `extra="forbid"`, longitudes de `data-model.md` y `TicketContextIn` cerrado;
  - en `schemas_capabilities.py`, `SupportTicketIn` (Companion) sin cambios y `SupportTicketOut` con `kind` y `status` añadidos.

  _Requisitos: 1.3, 1.8, 12.6_
- [x] T019 [US1] **Servicio: abrir y subir**, en `apps/api/src/nexus_api/services/support_tickets/__init__.py`:
  - `stage_upload(session, principal_actor, partner_id, file)`, que valida con `images.py`, guarda con `put_object` y crea la fila `ticket_uploads`;
  - `discard_upload`;
  - `open_ticket(...)`, la única que crea tickets. Hace:
    - el `AU-n` de `console_support_ticket_seq`;
    - el plazo con `sla.py` y la prioridad inicial;
    - las imágenes en espera ligadas, con la cuenta ≤ 5 en la transacción y `uploaded_by` = la persona;
    - el evento `open`;
    - las auditorías, con `target=ticket:AU-n` (R14);
    - `opened_by_name` de la membresía.

  El orden dueño → `apply_partner_to_session` es el de `support.py`.
  _Requisitos: 1.5, 1.8, 2.2, 2.3, 5.6, 7.2, 8.5, 11.1_
- [x] T020 [US1] **Rutas**, en `apps/api/src/nexus_api/api/console/support.py`:
  - `POST /uploads` (multipart, `python-multipart`, lectura con tope de 5 MB + 1);
  - `DELETE /uploads/{upload_id}`;
  - `POST /tickets` acepta las dos variantes y llama a `open_ticket`.

  Quitar `email=True` y el `emit` de `support.ticket_opened`. Quitar `_alert_auphere` salvo su línea de log, que pasa a `open_ticket`. Límite por persona como hoy, y uno aparte de 30 subidas por minuto. T015–T017 en verde.
  _Requisitos: 1.5, 1.9, 1.10, 2.1, 2.2, 10.3, 10.4, 10.5, 11.1_
- [x] T021 [US1] **Sin correo de soporte en ningún sitio.**
  - Retirar `support_alert_email` de `config.py`.
  - Quitar la redacción de soporte de `services/email_notices.py` (`:163-190`) y `SUPPORT_KINDS` de `tests/unit/test_email_notices.py`.
  - `tests/unit/test_support_internal_alert.py` pasa a probar que abrir un ticket no llama a `send_template`.
  - `EmailKind.INTERNAL_ALERT` se queda: lo usa `account_deletion.py`.

  _Requisitos: 10.3_

### Consola

- [x] T022 [P] [US1] **El `x-request-id` llega al navegador (R15).**
  - Pruebas en rojo en `apps/console/src/lib/__tests__/backend-request-id.test.ts` y `apps/console/src/lib/__tests__/failed-requests.test.ts`.
  - `BackendError.requestId` se lee de la respuesta en `attemptOnce`.
  - `run()` (`lib/actions.ts`) lo pone en el `ActionResult` de error.
  - `lib/failed-requests.ts` guarda como mucho 5, de 15 minutos, en `sessionStorage` y en `try/catch`, y se alimenta desde `lib/query`/los consumidores comunes de `ActionResult` y desde los `fetch` de route handlers.

  _Requisitos: 1.8_
- [x] T023 [P] [US1] **Los textos**, en `apps/console/src/i18n/lanes/support.ts` (nuevo, registrado en `i18n/messages.ts`): botón, diálogo, errores, contexto, tipos, impacto, adjuntos, envío y aviso breve, en es y en, sin punto y coma (`words.test.ts`). `shell.beta.hint` pasa de «Ayuda» a «Soporte».
  _Requisitos: 1.2, 1.3, 1.4, 1.6_
- [x] T024 [US1] **Llamadas**, en `apps/console/src/lib/backend/support.ts`: tipos de `contracts/support-api.md` escritos a mano, como los demás lanes, y `openTicket` y `discardUpload`.
  - Route handler `apps/console/src/app/api/support/uploads/route.ts`: POST con `withPermission` de `partner:read`, que reenvía multipart con `tokenFor`, como `app/api/lite/inbox/attachments/[id]/route.ts`, y devuelve el estado y el cuerpo tal cual.
  - Server action `openTicketAction` en `apps/console/src/app/(console)/soporte/actions.ts`.

  _Requisitos: 1.5, 2.1_
- [x] T025 [P] [US1] **Pruebas en rojo del diálogo**, en `apps/console/src/components/support/__tests__/new-ticket-dialog.test.tsx`:
  - abre con el foco en el tipo; Esc cierra y devuelve el foco al botón;
  - «Una idea» y «Una pregunta» quitan el impacto;
  - enviar vacío marca título y descripción y lleva el foco al primero, sin llamar a la acción;
  - un fallo mantiene todo y ofrece reintentar;
  - el éxito muestra `AU-n` y «Ver mi ticket»;
  - el borrador sobrevive a cerrar y abrir, y el texto a una recarga (`localStorage` simulado);
  - pegar una imagen crea una miniatura;
  - una imagen rechazada lo dice con su nombre y su motivo;
  - «Ver qué se envía» enseña el contexto;
  - axe sin violaciones.

  _Requisitos: 1.2, 1.3, 1.4, 1.6, 1.7, 1.8, 2.1, 2.2_
- [x] T026 [US1] **El borrador y las imágenes**, en `apps/console/src/components/support/draft-store.ts`: un almacén de módulo con `useSyncExternalStore` (tipo, título, descripción, cliente, impacto e imágenes en espera, con su id y su miniatura), con el texto en `localStorage` en `try/catch`.
  - `normalize-image.ts`: lienzo con tope de 2560 px, WebP 0,9 o PNG si ocupa menos, y rechazo local de lo que no es PNG, JPEG o WebP.
  - Tras `toBlob`, se comprueba `blob.type`: no todos los navegadores codifican WebP desde un lienzo y algunos devuelven PNG sin avisar. Si sale PNG y pesa más de 3,5 MB, se vuelve a codificar en JPEG 0,9. Ninguna imagen sale del navegador por encima de 4 MB.
  - Cada imagen se sube al elegirla (R2).

  _Requisitos: 1.7, 2.1, 2.2_
- [x] T027 [US1] **El diálogo**, en `apps/console/src/components/support/new-ticket-dialog.tsx`, con el `Dialog` de `@nexus/ui` a `sm:max-w-140`:
  - tipo como `SegmentedControl` con icono y palabra, título, descripción con ayuda según el tipo, cliente opcional (los clientes del partner) e impacto solo para fallos;
  - zona de imágenes (pegar en todo el diálogo, arrastrar, elegir archivo; «Editar» queda para la historia 4);
  - «Ver qué se envía» y «Mis tickets» a `/soporte`;
  - errores al enviar, no al escribir; reintentar; aviso breve de `sonner` si el diálogo se cerró antes de terminar.

  Tokens de `@nexus/ui`, sin hex. T025 en verde.
  _Requisitos: 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 2.1_
- [x] T028 [US1] **El botón y la entrada.**
  - `components/support/support-button.tsx` (Lucide `headset`, 16 px, objetivo ≥ 24 px, nombre accesible): abre el diálogo y recibe `build` y `shell` del servidor (R15).
  - En la cabecera de `console-shell-v2.tsx` va entre `ThemeSwitch` y `NotificationsBellMenu`; en `console-shell-v1.tsx`, junto a `NotificationsBell`. **Solo con sesión de partner**: nunca para una persona de cliente.
  - «Soporte» en el grupo `nav.group.account` de `components/shell/nav.ts` (con su `module` en `PARTNER_MODULES`) y `soporte` en `SECTION` de `crumbs-v2.ts`.
  - El layout lee `VERCEL_GIT_COMMIT_SHA` (7 caracteres).
  - Pruebas en `components/shell/__tests__/`: presente para partner, ausente para persona de cliente, la paridad de escritorio, axe.

  _Requisitos: 1.1, 1.2, 1.8, 12.7_

---

## Fase 4 — Historia 2: el equipo lo recibe, responde y lo lleva (P1)

**Objetivo:** la bandeja, el detalle de trabajo y el contador, con permisos de la 079.
**Prueba independiente:** la de la historia 2 de la spec.

### API

- [x] T029 [P] [US2] **Pruebas en rojo del panel**, en `apps/api/tests/integration/test_087_support_admin.py` (sustituye `tests/integration/test_admin_tickets.py`):
  - **Lista:** `GET /admin/tickets` con cada `view`, `kind`, `partner_id`, `priority`, `assignee`, `label` y `q`; orden 6.4 con `freezegun`.
  - **Recuentos:** `GET /counts`, con `nav` = nuevos sin asignar.
  - **Detalle:** `GET /{ticket_ref}` con notas, eventos, contexto y `partner_card`.
  - **Cambios:** `PATCH` de estado, prioridad, asignación, etiquetas, fecha límite y `shipped_url`, cada uno con su evento y su auditoría `operator:<email>`.
  - **Respuesta:** `POST /messages` firma «Laura de Auphere» (o «Equipo de Auphere» sin `display_name`), fija `first_response_at`, borra `response_due_at` y emite `support.reply` con `href` al ticket; en un oculto → 409.
  - **Nota:** `POST /notes` no emite nada, y con `upload_ids` da 422 (sin adjuntos, 2.5).
  - **Operadores:** `GET /operators` solo da los habilitados.
  - **Identidad y permisos:** sin `X-Operator-Id` → 400; operador deshabilitado → 400; rol `viewer` → 200 en lecturas y 403 en cada escritura.
  - **Sin correos:** ningún correo.
  - **Lo oculto no avisa:** en un ticket oculto y en uno interno, cambiar estado, prioridad y asignación no emite **ningún** aviso al partner.

  _Requisitos: 6.1, 6.2, 6.3, 6.4, 6.5, 7.4, 7.5, 8.1, 8.4, 8.5, 8.6, 8.7, 8.8, 9.3, 10.1, 10.3_
- [x] T030 [US2] **Avisos**, en `apps/api/src/nexus_api/services/support_tickets/notify.py`: los tipos de R7, sin correo (`email=False` explícito), con `dedupe_key` por ticket y evento. En `api/console/notifications.py`, `LINKS` gana `support.*` → `/soporte/{ticket}`, y `link_for()` rellena `{ticket}` desde `data.ticket_ref`. Ampliar `tests/unit/test_notification_links_047.py`.
  _Requisitos: 4.3, 10.1, 10.3_
- [x] T031 [US2] **Servicio del equipo**, en `services/support_tickets/__init__.py`: `reply_as_operator`, `add_note`, `update_ticket` (los campos de `PATCH`, con transiciones de `states.py`, eventos, auditoría, `status_changed_at`, `closed_at` y los avisos), `list_for_admin` (vistas, filtros, orden por SLA), `counts_for_admin` y `admin_detail` (con la tarjeta del partner: saldo, clientes, abiertos, alta, enlaces y otros 5 tickets). La firma usa la primera palabra de `display_name`.
  _Requisitos: 5.6, 6.1, 6.2, 6.3, 6.4, 6.5, 7.4, 8.1, 8.4, 8.5, 8.6, 8.7, 10.1_
- [x] T032 [US2] **Rutas**, en `apps/api/src/nexus_api/api/admin/tickets.py` y `schemas/admin_tickets.py`, sustituyendo las de F4: las de `contracts/support-api.md` § Panel, con `require_admin_token` + `require_enabled_operator` y `has_permission(role, "read"|"operate")`, `{ticket_ref}` como parámetro, y `POST /uploads` y `GET /attachments/{id}` del panel. Hasta T029 en verde.
  _Requisitos: 2.4, 2.5, 6.1–6.5, 8.1, 8.4, 8.8_
- [x] T033 [P] [US2] **El panel ya no cuenta abiertos.** `admin/overview.py` cuenta con el mismo criterio que `nav`; actualizar `tests/integration/test_admin_panel_overview.py`.
  _Requisitos: 6.5_

### Panel

- [x] T034 [P] [US2] **Llamadas**, en `apps/admin/src/lib/backend.ts`: `listTickets`, `ticketCounts`, `getTicket`, `patchTicket`, `replyTicket`, `addNote`, `createTicket` y `listTicketOperators`, siempre con `X-Operator-Id`. Route handlers `apps/admin/src/app/api/tickets/uploads/route.ts` (`routeOperator("operate")`) y `apps/admin/src/app/api/tickets/attachments/[id]/route.ts` (`routeOperator("read")`, con `nosniff` y `sandbox`).
  _Requisitos: 2.4, 2.5, 8.8_
- [x] T035 [P] [US2] **Pruebas en rojo del panel**, en `apps/admin/src/components/tickets/__tests__/`:
  - **Bandeja:** vistas con número, filtros, búsqueda, fila con reloj («Vencido 2 h», «En pausa», fecha) y círculo discontinuo sin asignar, y los estados cargando, vacío, error y parcial.
  - **Detalle:** dos modos con su borrador; la nota con fondo propio, «Nota interna · solo equipo» y «Guardar nota»; la respuesta con «Lo ve el partner» y «Enviar al partner»; sin respuesta si está oculto; sin controles para `viewer`; el contexto pintado como texto; la tarjeta con «Ver como» solo con `impersonate`.
  - axe en cada uno.

  _Requisitos: 6.1–6.6, 7.5, 8.1, 8.2, 8.3, 8.7, 8.9_
- [x] T036 [US2] **La bandeja**, en `apps/admin/src/app/(dashboard)/tickets/page.tsx` y `components/tickets/{ticket-inbox,ticket-row,ticket-filters}.tsx`, con Inter y los tokens del panel, sin vidrio. La barra de vistas va a la izquierda.
  _Requisitos: 6.1, 6.2, 6.3, 6.4, 6.6, 7.5_
- [x] T037 [US2] **El detalle de trabajo**, en `apps/admin/src/app/(dashboard)/tickets/[ref]/page.tsx` (sustituye `[id]`) y `components/tickets/{ticket-detail,ticket-composer,ticket-properties,partner-card}.tsx`, con sus server actions en `tickets/actions.ts` (`requireOperator("operate")`). Retirar `patchTicketStatus` de `partners/actions.ts` y `status-form.tsx`. Pegar con ⌘V en la respuesta. T035 en verde.
  _Requisitos: 2.1, 2.5, 8.1–8.9_
- [x] T038 [US2] **El contador**: `app/(dashboard)/layout.tsx` usa `ticketCounts().nav` en vez de `listTickets({status:"open"}).length`. Tests de `server-actions-require-operator` y de permisos en verde.
  _Requisitos: 6.5_

---

## Fase 5 — Historia 3: el partner sigue su ticket y contesta (P1)

**Objetivo:** Soporte en la consola con lista, detalle, respuestas, transiciones, lecturas y punto de no leídos.
**Prueba independiente:** la de la historia 3 de la spec.

### API

- [x] T039 [P] [US3] **Pruebas en rojo de Soporte**, en `apps/api/tests/integration/console/test_087_support_follow.py`:
  - **Lista:** `GET /tickets` con `state` y `q`, de todo el equipo, `opened_by` con `is_me`, `unread` y `counts`.
  - **Detalle:** la línea de tiempo con solo `open`, `status`, `reminder` y `link`; `blocked` sale como `in_progress`; sin prioridad, asignación, etiquetas, fecha límite ni notas.
  - **Responder:** en espera → `in_progress`, y el reloj vuelve a correr; en un final → 409.
  - **Transiciones:** `resolve`, `close` y `reopen` válidas e inválidas (409); ninguna para ideas.
  - **Lecturas:** `read` e `unread` por persona: la otra persona del mismo partner sigue con su no leído.
  - **Adjuntos:** `GET /attachments/{id}` da los bytes con `Content-Type`, `nosniff` y `no-store`; uno borrado → 404, y en el detalle `available=false`.
  - **Auto-avisos:** responder no avisa al propio partner.

  _Requisitos: 4.1–4.9, 5.1, 7.4, 10.5_
- [x] T040 [P] [US3] **Prueba de aislamiento en rojo, la (c) del plan**, en `apps/api/tests/isolation/test_087_console_ticket_scope.py`. Para un ticket de B, uno interno, uno oculto de A y un `AU-999999`, con la sesión de A, el detalle, `messages`, `transitions`, `read` y el adjunto responden **el mismo** 404 `Unknown ticket`, byte a byte. Una sesión de persona de cliente (consola de customers) recibe 401 o 403 en todo `/console/support/*`.
  _Requisitos: 12.1, 12.2, 12.5, 12.7_
- [x] T041 [P] [US3] **Prueba de aislamiento en rojo, la (b) del plan: el barrido**, en `apps/api/tests/isolation/test_087_console_sweep.py`.
  - **Siembra por el servicio, no con `INSERT`**: así aparecen también los avisos y las filas de auditoría que producen las escrituras de verdad. Un operador cambia estado, prioridad y asignación de un ticket oculto y de uno interno. La cadena `ZZ-087-SOLO-EQUIPO` va:
    - en una nota interna de un ticket visible de A;
    - en el título de un ticket interno;
    - en el de un ticket oculto de A;
    - en las etiquetas y en el `data` de un evento `assign` del visible.
  - **Recorre** todas las rutas `GET` de `/console*` (enumeradas como `_console_routes()` de `test_console_scope.py`, con los parámetros rellenos con referencias reales de A) con la sesión de A. La cadena no aparece en ninguna respuesta.
  - **Se comprueba a sí misma:** una ruta falsa que devuelve la cadena hace fallar el barrido.

  _Requisitos: 12.3, 12.5, 8.4_
- [x] T042 [US3] **Servicio del partner**, en `services/support_tickets/__init__.py`: `list_for_partner`, `partner_detail`, `reply_as_partner` (reabre según `states.py` y fija `response_due_at`), `partner_transition`, `mark_read`, `unread_count` y `read_attachment`. Todo bajo `apply_partner_to_session`; un ticket que no se alcanza es `None` y la ruta lo convierte en el 404.
  _Requisitos: 4.1–4.9, 5.1, 7.4_
- [x] T043 [US3] **Rutas**, en `api/console/support.py`: `GET /tickets`, `GET /tickets/{ticket_ref}`, `POST …/messages`, `POST …/transitions`, `POST …/read`, `GET /unread` y `GET /attachments/{attachment_id}`. Añadir los esquemas de Soporte con `body` a `ALLOWED_FIELDS_BY_SCHEMA` de `test_console_scope.py`, con la razón en una línea (R14). Hasta T039–T041 y `test_console_scope.py` en verde.
  _Requisitos: 4.1–4.9, 12.5_

### Consola

- [x] T044 [P] [US3] **Textos de los avisos** en `i18n/lanes/notices.ts`: `notif.kind.support.reply`, `.waiting`, `.resolved`, `.closed`, `.idea_status`, `.reminder`, `.opened_by_auphere`, y los de F4 `.ticket_opened` y `.capability_requested`, en es y en. Prueba en `components/notifications/__tests__/`: ninguno cae en «Aviso: {kind}».
  _Requisitos: 10.1, 10.2_
- [x] T045 [P] [US3] **Pruebas en rojo de Soporte**, en `apps/console/src/components/support/__tests__/`:
  - **Lista:** Abiertos y Resueltos con su número, búsqueda, fila con tipo, cliente, quién lo abrió, estado del partner y última actividad, y no leído en negrita con punto; los estados cargando (filas fantasma de la altura final), vacío con «Nuevo ticket», error con reintentar.
  - **Detalle:** la línea de tiempo con mensajes y eventos finos; los adjuntos, y uno borrado con su frase; el contexto enviado; responder con texto e imágenes y pegar; «Marcar como resuelto» y «Copiar enlace» en el menú ⋯; en resuelto, «¿Se ha arreglado?» con sus dos botones y la fecha de cierre; en cerrado, «Abrir un ticket nuevo sobre esto» con el enlace.
  - axe en todo.

  _Requisitos: 4.1–4.8_
- [x] T046 [US3] **Las páginas**: `apps/console/src/app/(console)/soporte/page.tsx` y `soporte/[ticketRef]/page.tsx` (`requirePartnerPrincipal()`, `can("partner:read")`), los componentes `support/{support-list,ticket-thread,ticket-composer,ticket-resolution}.tsx`, las acciones en `soporte/actions.ts` y el route handler `app/api/support/attachments/[id]/route.ts` (que pone `X-Content-Type-Options: nosniff` y `Content-Security-Policy: sandbox`). Abrir un ticket llama a `read`. T045 en verde.
  _Requisitos: 4.1–4.9_
- [x] T047 [US3] **El punto**: `app/api/support/unread/route.ts`, y un `useSupportUnread` con el ritmo y las reglas de la campana (60 s, pausa con la pestaña oculta, re-pide al cambiar de ruta), en `support-button.tsx` y en la entrada del menú. Prueba en `support/__tests__/support-button.test.tsx`.
  _Requisitos: 4.9_

---

## Fase 6 — Historia 4: capturar esta pantalla y señalar el problema (P2)

**Objetivo:** captura con lo privado tapado y editor con teclado.
**Prueba independiente:** la de la historia 4 de la spec, y el recorrido 3 de `quickstart.md` en Chrome, Safari y Firefox.

- [x] T048 [P] [US4] **`data-private` en lo que pinta datos de clientes finales**: las respuestas e instrucciones de `schedules/run-thread.tsx`, `item.test.first_message` en `builder/agent-improvements.tsx`, los extractos de `builder/agent-builder.tsx` y `copilot-panel.tsx`, nombres y correos de `clients/access/client-people-card.tsx`, y el número de WhatsApp del negocio en `clients/[ref]/layout.tsx` y `page.tsx`. Prueba en `components/support/__tests__/private-markers.test.tsx` que los monta y encuentra el atributo.
  _Requisitos: 3.2_
- [x] T049 [P] [US4] **Pruebas en rojo de la captura**, en `apps/console/src/components/support/__tests__/capture.test.ts`, con snapDOM simulado:
  - el diálogo se oculta antes de pintar y vuelve después;
  - cada nodo `data-private` del clon se sustituye por un bloque del mismo tamaño y sin texto;
  - un fallo devuelve el error que pinta el diálogo sin tocar el borrador;
  - snapDOM se importa con `import()` solo al capturar.

  _Requisitos: 3.1, 3.2, 3.4, 3.9_
- [x] T050 [US4] Implementar `components/support/capture.ts`, con `import("@zumer/snapdom")`, el filtro de privados, el diálogo oculto y la normalización de T026, y el botón «Capturar esta pantalla» en el diálogo. Si el navegador no puede (sin `foreignObject` en canvas), el botón no se pinta. T049 en verde.
  _Requisitos: 3.1, 3.2, 3.3, 3.4, 3.9_
- [x] T051 [P] [US4] **Pruebas en rojo del modelo del editor**, en `components/support/__tests__/annotation-model.test.ts`, puro y sin lienzo:
  - letras `A`, `R`, `T`, `O` y `C`;
  - colocar con dos Intro en el cursor, que se mueve con las flechas;
  - mover la marca elegida con las flechas (Mayús, 10 px);
  - Supr la quita;
  - ⌘Z deshace;
  - el recorte limita el lienzo;
  - «tapar» siempre es un rectángulo opaco con relleno sólido;
  - el aviso de tapar sale con una imagen pegada o subida y no con una capturada.

  _Requisitos: 3.5, 3.6, 3.7, 3.8_
- [x] T052 [US4] **El editor.**
  - `components/support/annotation-model.ts` (T051 en verde).
  - `annotation-editor.tsx`: `Dialog` a `sm:max-w-190`, konva con `import("konva")` dentro de un `useEffect`, la barra de herramientas con los tokens y nombres accesibles, el marcador rojo solo dentro de la imagen, y «Descartar cambios» y «Usar esta captura».
  - Al usarla, `stage.toBlob()` aplana, se normaliza (T026), se sube como imagen en espera nueva y se descarta la anterior.
  - «Editar» en cada miniatura del diálogo.

  _Requisitos: 3.5, 3.6, 3.7, 3.8, 3.9_

---

## Fase 7 — Historias 5 y 8: los tickets no se quedan colgados, y las capturas no se guardan para siempre (P2 y P3)

**Objetivo:** el trabajo `support-ticket-lifecycle`.
**Prueba independiente:** las de las historias 5 y 8 de la spec.

- [x] T053 [P] [US5] **Pruebas en rojo del ciclo**, en `apps/api/tests/integration/test_087_support_lifecycle.py`, con `freezegun`:
  - **Recordatorio:** a los 3 días en espera, una vez, con evento `reminder` y aviso; una segunda pasada no repite.
  - **Resolución:** a los 7 días en espera → `resolved`, con evento, auditoría `ticket.auto_resolve` y aviso.
  - **Cierre:** a los 7 días resuelto → `closed`, con `closed_at`, `ticket.auto_close` y aviso.
  - **Exclusiones:** ideas y ocultos, nada.
  - **Paralelo:** dos pasadas en paralelo no duplican nada.

  _Requisitos: 5.3, 5.4, 5.5, 5.7, 10.1_
- [x] T054 [P] [US8] **Pruebas en rojo de la retención**, en el mismo fichero:
  - **Borrado:** cerrado hace 91 días → objetos borrados del almacenamiento y filas fuera, `attachments_purged_at`, auditoría `ticket.attachments_purged` con la cuenta.
  - **Límite:** a los 89 días, nada.
  - **Ideas:** una idea `shipped` hace 91 días, igual.
  - **Fallo del almacenamiento:** si `delete_object` falla en uno, su fila se queda y la siguiente pasada lo termina.
  - **Imágenes en espera:** las de más de 24 h desaparecen del almacenamiento y de la tabla.

  _Requisitos: 13.1, 13.2, 13.3_
- [x] T055 [US5] Implementar `apps/api/src/nexus_api/services/support_tickets/lifecycle.py`: `run_lifecycle_once(session_factory, now)`. Como dueño con `apply_admin_to_session`, hace cada paso con `UPDATE … WHERE <condición> RETURNING`, emite los avisos y escribe la auditoría. No importa `images.py`. T053 y T054 en verde.
  _Requisitos: 5.3, 5.4, 5.5, 5.7, 13.1, 13.2, 13.3_
- [x] T056 [US5] **El cron**, en `apps/worker/src/nexus_worker/streams/support_ticket_cron.py`: `run_support_ticket_cron(*, stop, tick_seconds=900)`, con el patrón de `_loop` de `wallet_crons.py`. Hay que declararlo en los **tres** sitios a la vez:
  - `SCHEDULER_TASK_NAMES` de `bootstrap.py`;
  - el `_spawn("support-ticket-lifecycle", …)` de `scheduler_tasks`;
  - `ALL_EXPECTED` de `apps/worker/tests/unit/test_bootstrap_split.py`.

  Prueba unitaria del bucle en `apps/worker/tests/unit/test_support_ticket_cron.py`. Pasar **la suite entera del worker** y `mypy --strict` del worker.
  _Requisitos: 5.3, 5.4, 13.1_

---

## Fase 8 — Historias 6 y 7: tickets internos e ideas (P2 y P3)

- [x] T057 [P] [US6] **Pruebas en rojo de crear desde el panel**, en `test_087_support_admin.py`:
  - **Sin partner:** `POST /admin/tickets` sin partner da un ticket interno, y `partner_visible=true` sin partner da 422.
  - **Con partner y oculto:** no se ve en la consola (lista ni detalle) ni avisa.
  - **Con partner y visible:** sale «abierto por Auphere» en la lista del partner, con aviso `support.opened_by_auphere`.
  - **`PATCH partner_visible`:** a `true` lo muestra y avisa; a `false` sobre uno visible da 409.
  - **Tarea:** `kind=task` desde la consola da 422.
  - **Fecha límite:** `due_on` se ve en la fila.

  _Requisitos: 9.1, 9.2, 9.3, 9.4, 9.5_
- [x] T058 [US6] Implementar `create_from_panel` y la visibilidad de un solo sentido en el servicio, la ruta `POST /admin/tickets` y el diálogo `apps/admin/src/components/tickets/new-ticket-dialog.tsx`. El diálogo lleva el interruptor apagado sin partner, la frase de la maqueta J y el aviso de qué verá el partner al mostrarlo. Con su prueba vitest y axe. T057 en verde.
  _Requisitos: 9.1, 9.2, 9.3, 9.4, 9.5_
- [x] T059 [P] [US7] **Pruebas en rojo de ideas**:
  - **En la API:** los estados de la idea; `shipped_url` solo con `shipped` y `https://`; el aviso `support.idea_status` al cambiar de estado; sin reloj ni cierre automático.
  - **En la consola:** las etiquetas Recibida, En valoración, Planificada, Disponible con su enlace y Descartada; el diálogo sin pregunta de impacto.

  _Requisitos: 5.2, 5.5, 7.2, 1.3_
- [x] T060 [US7] Implementar lo que falte de ideas en el servicio, el panel (estados de idea en las propiedades y el campo del enlace) y la consola (etiquetas y enlace). T059 en verde.
  _Requisitos: 5.2_

---

## Fase 9 — El Companion, documentación y cierre

- [x] T061 **El Companion lee su ticket.**
  - En `companion/tools/actions.py`, `support_help` y `support_capability` releen `/console/support/tickets/{ticket_ref}`, y `_observed` da `ticket_visible=true` si responde.
  - Actualizar el comentario CO-08 y su prueba, en `tests/unit/` o `tests/isolation/test_companion_pilot_guarantees.py` (ver cuál la cubre). El `ticket_ref` vive en `result`, no en el `payload`: comprobar que la relectura puede usarlo; si no, verificar contra `GET /console/support/tickets?q=AU-n`.
  - `TicketRef` (`packages/companion-ui/src/components/support.tsx`) enlaza a `/soporte/{ref}`, con su prueba.

  _Requisitos: 11.1, 11.2_
- [x] T062 [P] **Documentación viva**, en el mismo commit que el código que describe:
  - **Nuevo, `docs/soporte-tickets.md`:** qué es, los estados, el SLA, quién ve qué, los avisos sin correo, la retención y el ciclo.
  - **Sin los correos de soporte:**
    - `docs/correos.md:84`;
    - `specs/051-correos-con-oficio/contracts/catalogo.md` (filas de soporte y §20);
    - `docs/companion/PLAN-CO-08.md` (146 y 358);
    - `CONTRACT-V2.md` está **congelado**: no se reescribe su §4.3. Se añade al final una **Enmienda v2.4**, como las v2.1 a v2.3: el ticket aterriza en la tabla de tickets, sin aviso de campana al abrir y sin correo interno.
  - **En la KB:** la nota `research/2026-12-01-tickets-de-partners` enlaza ya a esta carpeta, y se añade el estado.

  _Requisitos: 10.3, 11.1_
- [x] T063 **Las suites de lo tocado y las rápidas:**
  - `./scripts/verify.sh lint`;
  - las pruebas de la 087 y `tests/isolation/` entera;
  - la suite del worker;
  - `./scripts/verify.sh js`, que incluye `next build` de la consola y del panel;
  - `./scripts/verify.sh mobile`: un texto nuevo de consola ya rompió antes `test-mobile`.

  Todo en verde, sin `skip`.
  _Requisitos: todos_
  Hecho el 2026-12-01: `verify.sh lint`, `js` y `mobile` en verde; aislamiento entero 4513 pasan (1 `skip` de `test_37`, anterior a esta rama); las de la 087 y la del worker en verde. El panel, además, con su `tsc`, `eslint`, `vitest` y `next build`.
- [x] T064 **Puertas de UI** (CLAUDE.md del workspace), sobre el diálogo, el editor, Soporte, la bandeja y el detalle:
  - `ui-states-checklist`;
  - `a11y-audit`, incluido WCAG 2.5.7 en el editor;
  - `responsive-audit` a 360, 768, 900, 1280 y 1920 px, con cadenas largas y zoom al 200 %;
  - `design-tokens`.

  Nada en rojo.
  _Requisitos: 1.2, 3.7, 4.8, 6.6_
  Hecho el 2026-12-01 en Chromium: axe (WCAG 2.2 AA) sin violaciones en Soporte, su detalle, la bandeja, el detalle del panel, los dos diálogos «Nuevo ticket» y el editor, en claro y oscuro; los cinco estados con prueba en la consola y en el panel; editor manejado solo con teclado (2.5.7); sin desbordes a 360, 375, 720, 768, 900, 1280, 1440 y 1920 px con un título de 120 caracteres en alemán; sin hex ni paletas fuera de los tokens. Arreglados en el recorrido: el aviso de estado que no partía en móvil, el título de la lista a dos líneas, las pestañas del compositor del panel (`flex-col`) y «Ver mi ticket» como enlace.
- [x] T065 **Seguridad:** `/cso` y `tenant-security-audit` sobre la rama, porque hay subida de ficheros, entrada no confiable y aislamiento. Cualquier HIGH o CRITICAL se arregla o se acepta por escrito.
  _Requisitos: 2.2, 2.3, 2.4, 12.1–12.7_
  Hecho el 2026-12-01: `tenant-security-audit` con sus arreglos (ritmo de respuestas y tope de subidas pendientes) y `/cso --diff` sin hallazgos por encima de 8/10; informe local en `.gstack/security-reports/`. Pillow 13.0.0, konva 10.9.1 y snapDOM 3.7.6 sin avisos en OSV ni scripts de instalación.
- [x] T066 **Recorrido de `quickstart.md`** en local (pasos 1–11). Las capturas, en Chrome, Safari y Firefox de escritorio. Lo que no se pueda en local queda anotado para staging.
  _Requisitos: 3.3, CE-001–CE-008_
  Hecho el 2026-12-01 en Chromium. **En el navegador:** pasos 1 a 6, 8 y 10 (abrir con captura y marcas de teclado; borrador; panel con respuesta, nota, asignación, estado y una imagen adjunta que llega a la consola; viewer solo lectura; punto y campana, vuelta a «En curso», resuelto y reabierto; interno, oculto con partner y «Mostrar al partner»; cerrado y uno nuevo enlazado) y la historia 7 (una idea hasta «Disponible» con su enlace). **Solo en pruebas:** el 7 (no hay un segundo partner en la base local; lo cubre el barrido de aislamiento), el 9 (ciclo de vida, con el reloj movido) y el 11 (Companion, apagado en el partner de prueba). El recorrido encontró un fallo que las pruebas no veían: la lista y el punto de Soporte fallaban para quien había leído dos tickets o más (subconsulta sin correlacionar); arreglado con su prueba. **Safari y Firefox quedan para staging**: aquí solo hay Chromium de Playwright.

---

## Fase 10 — Lo que encontró la prueba en staging (2026-12-01)

Luis probó la rama en staging tras el PR 84. Fallos del editor y un cambio de icono; nada de la API ni de la app móvil.

- [x] T067 [US4] **Pulsar sobre la captura no tumba la consola, el cursor de teclado solo sale con el teclado, y añadir un texto no envía el ticket.** La prueba primero, en rojo: `apps/console/src/components/support/__tests__/annotation-editor.test.tsx`, con konva sustituido por un lienzo falso que dispara sus eventos; reproduce `Cannot read properties of null (reading 'x')`. Causa: `pointerup` leía `start` dentro de un actualizador de estado que React ejecuta después, cuando `start` ya es `null`; el error subía al límite de la ruta («No se pudo cargar esta pantalla»). Arreglo: la acción `pointer` del modelo (`annotation-model.ts`) recibe los dos puntos ya leídos; un clic sin arrastrar suelta la marca elegida y no deja una invisible, salvo con «Texto»; el cursor sigue al puntero. El cursor se pinta solo tras una tecla o con el foco por teclado (`:focus-visible`), y lo quitan el ratón y la pérdida del foco. Al revisarlo en el navegador apareció un tercero: el editor vive dentro del formulario de «Nuevo ticket» y React lleva el envío a través del portal, así que añadir un texto enviaba el ticket (o saltaba a su título vacío) con el editor abierto; el formulario del texto corta la propagación, con su prueba en rojo primero.
  _Requisitos: 3.5, 3.7, 3.10_
  Hecho el 2026-12-01: las cinco pruebas del editor en verde, `verify.sh js` en verde, y en Chromium (consola local) clic sin marca, flecha arrastrada, texto con un clic, cursor que aparece con Tab o con una flecha y se va con el ratón, sin errores en la consola.
- [x] T068 **El acceso a Soporte lleva auriculares (Lucide `headset`), no un salvavidas**, a petición de Luis: la barra, el menú del perfil, la navegación del teléfono (shell v2) y la tarjeta de soporte del Companion. `docs/soporte-tickets.md` y `quickstart.md` lo nombran así. La fila «Soporte» de Ajustes en la app móvil (un correo, anterior a la 087) no se toca: la app no es para partners.
  _Requisitos: 1.1_

---

## Dependencias

- **Fase 1** → **Fase 2** → todo lo demás.
- **US1 (fase 3)** antes que **US3 (fase 5)**: Soporte necesita tickets abiertos desde la consola.
- **US2 (fase 4)** depende solo de la fase 2. Sus avisos (T030) los usa US3.
- **US4 (fase 6)** depende de T026–T027, el diálogo y la normalización.
- **US5/US8 (fase 7)** dependen de T011 (estados) y T012 (borrar).
- **US6/US7 (fase 8)** dependen de US2 y US3.
- **Fase 9** al final.

## En paralelo

- En la fase 2: T004, T005, T008, T010, T012 y T013 (pruebas) a la vez; después T009, T011 y T014.
- Tras la fase 2, la API de US1 (T015–T021) y la de US2 (T029–T033) tocan ficheros distintos, salvo el `__init__` del servicio: ese, en serie.
- La consola (T022–T028, T044–T047) y el panel (T034–T038) no comparten ficheros.

## Estrategia

MVP = fases 1 a 5 (abrir, recibir y seguir). Luego captura, ciclo de vida, internos e ideas, y cierre. Todo entra en la misma entrega (D8); el orden solo decide qué queda probado primero si el trabajo se corta.

## Análisis (`/speckit-analyze`, 2026-12-01)

| ID | Categoría | Gravedad | Dónde | Qué | Qué se hizo |
|---|---|---|---|---|---|
| E1 | Cobertura | MEDIA | spec 3.3 | Ninguna tarea citaba que la captura se lea en Chrome, Safari y Firefox | Citado en T050 y T066 (el recorrido en los tres navegadores) |
| C1 | Infraespecificación | BAJA | spec 2.5, T029 | Que una nota con `upload_ids` se rechace queda implícito en `extra="forbid"` | Se prueba en T029 junto a las notas |
| F1 | Coherencia | BAJA | contrato, research R1 | La propuesta hablaba de react-konva; el plan lo descarta | El plan y R1 dicen por qué; la spec no nombra librerías |

- **Cobertura:** 81 de 81 criterios con al menos una tarea; 66 tareas, todas con `_Requisitos_`.
- **Constitución:** sin conflictos. §I con cinco pruebas de aislamiento (T004, T017, T040, T041 y los barridos que ya existen); §VIII con tres licencias citadas; sin medidor (no gasta).
- **Ambigüedades abiertas:** ninguna. **Duplicados:** ninguno.
- **Veredicto:** en verde para `/speckit-implement`.
