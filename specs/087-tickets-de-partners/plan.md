# Plan de implementación: tickets de partners, de la consola al panel

**Rama**: `087-tickets-de-partners` | **Fecha**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/087-tickets-de-partners/spec.md`, con las decisiones D1–D8 y las dos respuestas de Luis en Clarificaciones. El diseño está en [research.md](research.md), [data-model.md](data-model.md), [contracts/support-api.md](contracts/support-api.md) y [quickstart.md](quickstart.md).

## Resumen

Se construye encima de F4, no al lado.

- **Una migración** amplía `tickets` (partner opcional, tipo, título, cuerpo, origen, impacto, prioridad, asignación, etiquetas, fecha límite, contexto, `partner_visible`, plazos) y crea `ticket_messages`, `ticket_internal_notes`, `ticket_attachments`, `ticket_uploads` y `ticket_reads`. La visibilidad del partner es `partner_id = GUC AND partner_visible` en `tickets`, y las tablas hijas la heredan por `EXISTS` sobre el padre (R3). Las notas internas solo tienen política de administración (R4). Las filas de F4 se traducen y conservan su `AU-n`.
- **Un servicio único** (`services/support_tickets/`) con las reglas: estados y transiciones (R5), reloj de SLA (R6), avisos (R7), subidas (R2) y retención (R12). La consola, el panel, el Companion y el worker solo lo llaman a él.
- **La API**: `/console/support/*` amplía el POST de F4 (aditivo para el Companion) y añade lista, detalle, respuestas, transiciones, lecturas, no leídos, subidas y adjuntos. `/admin/tickets/*` sustituye a la de F4 con bandeja, recuentos, detalle, cambios, respuestas, notas, creación, subidas y operadores. Se quitan los dos correos (R8).
- **El worker**: un trabajo `support-ticket-lifecycle` cada 15 minutos (recordatorio, resolución y cierre automáticos, borrado a los 90 días, limpieza de subidas en espera).
- **La consola**: icono y entrada de menú en los dos shells, diálogo «Nuevo ticket» con borrador, pegar/subir/capturar (snapDOM) y editor (konva), vistas `/soporte` y `/soporte/[ref]`, punto de no leídos, textos de la campana y `data-private` en lo que pinta datos de clientes finales.
- **El panel**: bandeja con vistas y filtros, detalle de trabajo con respuesta y nota, tarjeta del partner, diálogo de nuevo ticket y el contador del menú.

## Contexto técnico

- **Lenguaje:** Python 3.12 (API y worker; `uv`; `mypy --strict`) y TypeScript estricto (consola y panel: Next.js 16.2.11; React 19.2.4 en `package.json`, 19.3 canary vendida por Next en el App Router).
- **Dependencias nuevas:** `@zumer/snapdom@3.7.6` y `konva@10.9.1` en `apps/console`, MIT las dos; `pillow==13.0.0` en `apps/api`, MIT-CMU (R1). Cambian `pnpm-lock.yaml` y `apps/api/uv.lock`, así que `verify.sh locks` difiere de `develop` hasta fusionar, que es lo esperado.
- **Almacenamiento:** Postgres con RLS forzada; S3 de medios (`NEXUS_MEDIA_S3_*`) con prefijo `support/`. `MediaStorage` gana `put_object` y `delete_object` (R12); el rol de las tareas ya puede borrar.
- **Pruebas:**
  - pytest (unitarias, integración y aislamiento) con base propia (`nexus_test_087`) y Redis propio;
  - el barrido nuevo de la consola para la marca de una nota interna;
  - la suite del worker (contrato de nombres del cron);
  - vitest y axe en la consola y el panel.
- **Plataforma:** API y worker en AWS (ECS); consola y panel en Vercel (límite de 4,5 MB por petición, R2). La app Auphere Customers no se toca, salvo regenerar su OpenAPI.
- **Rendimiento:** decenas de tickets por semana; la bandeja trae como mucho 200 filas; las listas responden en menos de 300 ms con índices por partner y estado.
- **Restricciones:** la consola no guarda credenciales del backend; ningún correo; la captura y el editor se cargan solo al abrir el diálogo.
- **Escala:** 20–100 partners, 3–5 personas en el equipo.

## Comprobación contra la constitución

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento; partner del contexto | ☑ | **Pruebas nuevas en `tests/isolation/`:** (a) RLS: con el GUC de A, cero filas de B en las seis tablas; cero filas de tickets internos u ocultos y de todo lo que cuelga de ellos; cero notas internas siempre; (b) barrido: con una nota interna, un ticket interno y uno oculto marcados con una cadena única, **ninguna ruta GET de `/console/*`** (enumeradas desde la app, no listadas a mano) la devuelve; (c) API: 404 idéntico para ajeno, interno, oculto e inexistente en detalle, respuesta, transición, lectura y adjunto; (d) un cuerpo de consola con `priority`, `partner_visible`, `labels`, `role`… da 422 y el contexto guardado lleva el rol de la sesión; (e) una imagen en espera de otra persona o de otro partner no se puede usar. `test_console_scope.py` cubre la pertenencia de las rutas nuevas sin tocarlo. |
| II | Superficie de confianza | ☑ | `0`. Las rutas nuevas son de la API de la consola y del panel, con sus sesiones de siempre. La captura la hace la página de la consola en el navegador del partner: no hay agente con navegador (superficie 1). Las subidas pasan por la API, sin URL firmada al navegador (R2). |
| III | Lo leído es dato | ☑ | El contexto que manda el navegador y todo texto del partner se guardan como datos y se pintan como texto, también en el panel (8.9). El Companion no lee los tickets para decidir nada: su comprobación solo compara el `AU-n`. |
| IV | Acción consecuente con humano; auditoría nombra a la persona | ☑ | Toda escritura del panel exige `X-Operator-Id` y la auditoría dice `operator:<email>`; las de la consola, `console:<email>`. Lo automático firma `system` y deja evento y auditoría. Nada se borra salvo los adjuntos por retención, que es la regla D7, con su auditoría. |
| V | Estados honestos; la ausencia se diseña | ☑ | Lista y detalle con cargando (filas fantasma), vacío, error y parcial (adjunto borrado o que no carga). Sin captura posible, el botón no aparece. El viewer no ve controles de escritura. El estado `blocked` no se le pinta al partner como algo distinto de En curso, porque no le pide nada. |
| VI | Por API | ☑ | No aplica: ningún agente opera la consola. El Companion sigue llamando a la API. |
| VII | Test primero | ☑ | Cada criterio nace como prueba en rojo (`tasks.md`). Ningún `skip`. |
| VIII | Licencias | ☑ | snapDOM 3.7.6 y konva 10.9.1 (MIT) y Pillow 13.0.0 (MIT-CMU): párrafos citados en R1. react-konva descartada (R1). |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-12-01-tickets-de-partners]]`, que enlaza a esta carpeta. |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 1 (RLS por partner y visibilidad, tablas hijas, notas internas) y 6 (logs con partner) | Las pruebas (a)–(e) de la fila I, en `tests/isolation/` |
| **Licencias** | `@zumer/snapdom@3.7.6` (MIT), `konva@10.9.1` (MIT) y `pillow==13.0.0` (MIT-CMU), citadas en R1 | Las dos tareas de instalación |
| **Medidor** | Nada nuevo: no llama al modelo ni a herramientas de pago. El Companion ya mide sus llamadas | — |

## Fases (en una entrega, D8; cada una deja algo probado)

1. **Cimientos.** Migración, modelos, servicio de estados y SLA, y las pruebas de aislamiento de la base en rojo y luego en verde.
2. **Abrir (historia 1).** Subidas, POST ampliado, contexto, quitar los correos, y el diálogo de la consola con pegar y subir.
3. **Panel (historia 2).** Bandeja, recuentos, detalle, cambios, respuestas, notas y contador del menú.
4. **Seguir (historia 3).** Lista, detalle, respuestas, transiciones, lecturas, no leídos, avisos con texto y el barrido de aislamiento.
5. **Capturar y anotar (historia 4).** `data-private`, snapDOM, editor con teclado.
6. **Ciclo de vida y retención (historias 5 y 8).** El trabajo del worker.
7. **Internos e ideas (historias 6 y 7).**
8. **El Companion, documentación y cierre.** Companion por el mismo camino, docs, OpenAPI, verify y puertas de UI, `/cso`.

**Por qué este orden.** Las historias 1–3 son el MVP y dependen de la base. La captura es independiente y va después porque la historia 1 ya funciona con pegar. El worker va cuando los estados ya existen.

## Estructura

### Documentación

```text
specs/087-tickets-de-partners/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/support-api.md
├── checklists/requirements.md
└── tasks.md            (/speckit-tasks)
docs/soporte-tickets.md                                  nuevo: la spec viva de los tickets
docs/ (catálogo de correos de la 051)                    sin los dos correos de soporte
```

### Código que cambia

```text
# API
apps/api/pyproject.toml, uv.lock                                    pillow==13.0.0
apps/api/alembic/versions/0246_support_tickets_v2.py                nuevo
apps/api/src/nexus_api/db/models/support_ticket.py                  columnas nuevas + 5 modelos
apps/api/src/nexus_api/services/media_storage/storage.py            put_object, delete_object (S3 y memoria)
apps/api/src/nexus_api/services/support_tickets/__init__.py         nuevo: la puerta única
apps/api/src/nexus_api/services/support_tickets/states.py           nuevo: R5
apps/api/src/nexus_api/services/support_tickets/sla.py              nuevo: R6
apps/api/src/nexus_api/services/support_tickets/images.py           nuevo: R2 (Pillow, solo aquí)
apps/api/src/nexus_api/services/support_tickets/notify.py           nuevo: R7
apps/api/src/nexus_api/services/support_tickets/lifecycle.py        nuevo: R12 (lo llama el worker)
apps/api/src/nexus_api/api/console/support.py                       POST ampliado, sin correos, rutas nuevas
apps/api/src/nexus_api/api/console/schemas_support.py               nuevo
apps/api/src/nexus_api/api/console/schemas_capabilities.py          SupportTicketIn/Out: la variante de consola
apps/api/src/nexus_api/api/console/notifications.py                 LINKS con {ticket}
apps/api/src/nexus_api/api/admin/tickets.py                         sustituido
apps/api/src/nexus_api/schemas/admin_tickets.py                     sustituido
apps/api/src/nexus_api/companion/tools/actions.py                   verificar leyendo el ticket
apps/api/src/nexus_api/services/email_notices.py                    sin los avisos de soporte por correo
apps/api/src/nexus_api/config.py                                    sin support_alert_email
apps/api/tests/isolation/test_087_*.py                              nuevos (fila I)
apps/api/tests/isolation/test_console_scope.py                      ALLOWED_FIELDS_BY_SCHEMA de Soporte
apps/api/tests/isolation/test_21_rls_covers_every_tenant_table.py  PARTNER_FORCE_TABLES

# Worker
apps/worker/src/nexus_worker/streams/support_ticket_cron.py         nuevo
apps/worker/src/nexus_worker/bootstrap.py                           SCHEDULER_TASK_NAMES + _spawn
apps/worker/tests/unit/test_bootstrap_split.py                      ALL_EXPECTED

# Consola
apps/console/package.json                                           @zumer/snapdom, konva
apps/console/src/lib/backend.ts                                     BackendError.requestId
apps/console/src/lib/actions.ts                                     requestId en el error de run()
apps/console/src/lib/failed-requests.ts                             nuevo: registro en el navegador (R15)
apps/console/src/lib/backend/support.ts                             nuevo: tipos y llamadas
apps/console/src/app/api/support/uploads/route.ts                   nuevo: subir una imagen
apps/console/src/app/api/support/attachments/[id]/route.ts          nuevo: los bytes, con nosniff y sandbox
apps/console/src/app/api/support/unread/route.ts                    nuevo: el punto
apps/console/src/app/(console)/soporte/page.tsx, [ticketRef]/page.tsx, actions.ts   nuevos
apps/console/src/components/support/*                               nuevo: botón, diálogo, borrador, adjuntos, captura, editor, lista, detalle, compositor
apps/console/src/components/shell/console-shell-v1.tsx, console-shell-v2.tsx, nav.ts, crumbs-v2.ts, console-frame.tsx
apps/console/src/components/notifications/render.ts                 sin cambios: basta con las claves
apps/console/src/i18n/lanes/support.ts, notices.ts, messages.ts     textos nuevos y notif.kind.support.*
apps/console/src/components/{schedules/run-thread,builder/agent-improvements,builder/agent-builder,clients/access/client-people-card}.tsx   data-private

# Panel
apps/admin/src/lib/backend.ts                                       llamadas de tickets con X-Operator-Id
apps/admin/src/app/(dashboard)/tickets/page.tsx, [ref]/page.tsx, actions.ts   sustituidos
apps/admin/src/app/api/tickets/uploads/route.ts, attachments/[id]/route.ts    nuevos
apps/admin/src/components/tickets/*                                 nuevo: bandeja, fila, detalle, compositor, propiedades, tarjeta, diálogo
apps/admin/src/app/(dashboard)/layout.tsx                           contador desde /admin/tickets/counts
apps/admin/src/app/(dashboard)/partners/actions.ts                  fuera patchTicketStatus

# Documentación
docs/soporte-tickets.md (nuevo), docs/correos.md, docs/companion/PLAN-CO-08.md, CONTRACT-V2.md,
specs/051-correos-con-oficio/contracts/catalogo.md
```

## Complejidad que hay que justificar

| Qué | Por qué | Lo más sencillo, descartado |
|---|---|---|
| Tabla `ticket_uploads` e imágenes de una en una | Vercel corta las peticiones a 4,5 MB; cinco capturas no caben en una (R2) | Subir todo con el ticket: no cabe. URL firmada al navegador: superficie nueva y sin validar |
| konva imperativo en vez de react-konva | react-konva trae un reconciliador de React 19.2 y la consola ejecuta la 19.3 de Next (R1) | react-konva 19.2.7: desajuste de React sin garantía. Subir a 19.3: fuera de esta spec |
| Una columna `status` con estados de dos máquinas (R5) | Ideas y tickets comparten tabla, bandeja y transiciones del panel (D4) | Dos columnas o dos tablas: duplica bandeja y servicio |
| `requestId` en `BackendError` y en el error de `run()`, y un registro en el navegador (R15) | La spec pide los identificadores de las últimas peticiones fallidas (1.8), y hoy la consola los tira | Pedírselos al partner: no los ve. Guardarlos en la API por persona: otra estructura en Redis para algo que el navegador ya tiene |
