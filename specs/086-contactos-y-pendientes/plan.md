# Plan de implementación: un contacto, una forma de encontrarlo, y los pendientes de la revisión

**Rama**: `086-contactos-y-pendientes` | **Fecha**: 2026-11-29 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/086-contactos-y-pendientes/spec.md`, con las respuestas de Luis en Clarificaciones. El diseño está en [research.md](research.md), [data-model.md](data-model.md), [contracts/contacts-api.md](contracts/contacts-api.md) y [quickstart.md](quickstart.md).

## Resumen

**Parte A: dos reglas y una búsqueda.**
- **Encontrar a una persona** (`services/contacts/identity.py`): el orden del worker, con el teléfono normalizado y la equivalencia `52`/`521`. La usan el worker, Reservas, la lista de espera, las llegadas sin cita y el outbox.
- **A qué teléfono escribir** (`services/contacts/reach.py`): nunca el id de Meta. La usan los avisos, el outbox, el agente y el envío.
- **Buscar contactos** (`GET /console/lite/contacts`): solo para quien ve la Bandeja.
- **En Reservas:** se elige el contacto al crear y la cita lleva su `customer_id`. Si el contacto no tiene teléfono, se pide y se guarda en él, y eso vincula su WhatsApp (decisión de Luis, con el riesgo aceptado).
- **En la Bandeja:** «Crear cita» abre Reservas con el contacto elegido.
- **El agente** pide el teléfono si el contacto no lo tiene.

**Parte B: los once pendientes.** Cada uno es un cambio pequeño en el sitio que dice la investigación.

**Ninguna migración ni dependencia nueva.**

## Contexto técnico

- **Lenguaje:** Python 3.12 (API, worker y MCP; `uv`; `mypy --strict`) y TypeScript estricto (consola: Next.js 16, React 19).
- **Dependencias:** las que ya hay. En la consola, ninguna nueva: `BroadcastChannel` y `navigator.locks` son del navegador.
- **Almacenamiento:** Postgres con RLS forzada. Sin migración; `customers.phone` ya existe y está indexado.
- **Pruebas:**
  - pytest (unitarias, integración y aislamiento) con base propia (`nexus_test_086`, Redis 12);
  - vitest y axe en la consola;
  - el barrido de firmas de herramientas (`test_reservas_customer_axis`, `test_51`).
- **Plataforma:** la API y el worker en AWS (ECS), la consola en Vercel. La app Auphere Customers no se toca, salvo regenerar su OpenAPI.
- **Rendimiento:** la búsqueda responde en el caso normal en menos de 300 ms con decenas o cientos de contactos por cliente (`ILIKE` acotado por `tenant_id`). Con el cliente más grande de prod se mide en staging.
- **Restricciones:**
  - `identifier` nunca se reescribe y dos contactos nunca se unen solos (spec 050, D2);
  - las herramientas del agente nunca aceptan un contacto como argumento (garantía 8);
  - la consola no guarda credenciales del backend.
- **Escala:** por cliente, cientos de contactos. Once arreglos sueltos en la parte B.

## Comprobación contra la constitución

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento; `tenant_id` del contexto | ☑ | **Pruebas nuevas en `tests/isolation/`:** (a) la búsqueda y la ficha solo devuelven contactos del cliente, y un `customer_id` ajeno al crear responde igual que uno que no existe; (b) el teléfono que da el cliente al agente solo se escribe en el contacto del turno, y reclamar uno ajeno responde igual; (c) por la puerta real del worker, `52`/`521` caen en el mismo contacto y dos números distintos nunca; (d) el juez no recibe nada de otro agente ni de otro negocio (CSO-1). Los barridos `test_reservas_customer_axis` y `test_51` se amplían solo para `reservas.create.phone`, con su justificación (Complexity Tracking). **Riesgo aceptado por Luis (2026-11-29):** el teléfono no verificado vincula (spec, Clarificaciones). |
| II | Superficie de confianza | ☑ | `0`, la que ya está abierta. Dos rutas nuevas (contactos y clientes de Consumo) con los permisos de siempre. |
| III | Lo leído es dato | ☑ | Los nombres y los @usuario de la búsqueda se pintan como texto. El teléfono que da el cliente se valida como teléfono y nunca se interpreta. |
| IV | Acción consecuente con humano | ☑ | Crear una cita sigue siendo cosa de una persona o del agente, como hoy. Guardar el teléfono en un contacto deja historial: el contacto lo registra con quién lo escribió (`person` o `agent`). |
| V | Estados honestos; la ausencia se diseña | ☑ | **Sin Bandeja**, el campo funciona como hoy, sin contactos y sin avisar de lo que falta. **Sin acceso a Reservas**, se dice, en vez de enseñar datos viejos (UI-3). **Sin canal**, la agenda lo dice en esa cita. **La búsqueda** tiene sus cinco estados: cargando, vacío, error, parcial e ideal. |
| VI | Por API | ☑ | No aplica: ningún agente opera la consola. |
| VII | Test primero | ☑ | Cada criterio nace como prueba en rojo (`tasks.md`). Ningún `skip`. |
| VIII | Licencias | ☑ | Ninguna dependencia nueva. |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-11-26-beta-jemma-p0-p1]]`, secciones «Revisión antes de producción» y «Spec 086 abierta». |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantías 1 (RLS), 7 (el juez solo ve su tenant) y 8 (el cliente final dentro del tenant) | Las pruebas (a), (b), (c) y (d) de la fila I, en `tests/isolation/` |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | Nada nuevo: no llama al modelo ni a herramientas de pago. Los avisos de WhatsApp ya existen, y esta spec cambia a quién llegan, no cuántos salen | — |

## Fases (cada una se puede fusionar sola)

1. **Pendientes (parte B).** UI-3, UI-4, UI-7, BE-3, BE-4, UI-5, UI-6, UI-8, CSO-1 y la cuota. El reutilizar de la pasada completa del constructor espera a que el PR 81 (084) esté en `develop`, porque toca el mismo fichero y su mismo patrón.
2. **Las dos reglas.** `services/contacts/identity.py` y `reach.py`. Reservas, la lista de espera y el outbox pasan a usarlas, y los avisos, el `_contact` del MCP y `outbound.py` usan la de a qué teléfono escribir. El worker todavía no.
3. **Elegir el contacto.** La búsqueda y la ficha (contrato §1 y §2), `customer_id` en las tres rutas de creación (§3), el detalle de la Bandeja (§4) y la consola: el campo con sugerencias en los tres diálogos y «Crear cita». Al final se regenera el OpenAPI de la app.
4. **El agente.** `reservas.create.phone` (§6), el canal de la conversación en la cita, y la ampliación justificada de los barridos con su prueba de aislamiento.
5. **Los mensajes que entran.** `upsert_customer` busca con la regla única. Su prueba de aislamiento entra por la puerta real del worker.
6. **Duplicados y documentación.** El guion de solo lectura y los documentos de `docs/`: `reservas.md`, `consola-lite.md`, `canales.md`, `console.md` y `agentes.md`.

**Por qué este orden.** La parte B y la agenda no dependen del worker. La fase 5, la de más riesgo (garantía 8), va sola y al final, con su propia prueba.

## Estructura

### Documentación

```text
specs/086-contactos-y-pendientes/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/contacts-api.md
├── checklists/requirements.md
└── tasks.md            (/speckit-tasks)
```

### Código que cambia

```text
# Parte A
apps/api/src/nexus_api/services/contacts/identity.py        nuevo: encontrar a una persona, formas de un teléfono
apps/api/src/nexus_api/services/contacts/reach.py           nuevo: a qué teléfono escribir
apps/api/src/nexus_api/services/contacts/search.py          nuevo: búsqueda y ficha (ContactSummary)
apps/api/src/nexus_api/api/console/lite/contacts.py         nuevo: GET /contacts y /contacts/{id}
apps/api/src/nexus_api/api/console/lite/__init__.py         montar el router
apps/api/src/nexus_api/services/reservations/core.py        contact_customer → identity; comprobar customer_id; teléfono
apps/api/src/nexus_api/services/reservations/waitlist.py    ídem
apps/api/src/nexus_api/services/reservations/automation.py  destinatario → reach
apps/api/src/nexus_api/api/console/lite/reservas.py         customer_id en bookings, waitlist y walkins
apps/api/src/nexus_api/api/console/lite/reservas_schemas.py los campos nuevos y phone_kept_on_booking
apps/api/src/nexus_api/api/console/lite/inbox.py            customer_id y can_book en el contacto
apps/worker/src/nexus_worker/streams/reservation_outbox_cron.py  _find_customer → identity
apps/worker/src/nexus_worker/streams/outbound.py            destinatario de WhatsApp → reach
apps/worker/src/nexus_worker/persistence/messages.py        upsert_customer busca con identity (fase 5)
apps/mcp/src/nexus_mcp/servers/reservas/schemas.py          CreateInput.phone
apps/mcp/src/nexus_mcp/servers/reservas/tools.py            _contact → reach; phone_required; el canal de la conversación
apps/api/src/nexus_api/services/agent_spec/validator.py     reservas.create.phone admitido
apps/api/scripts/count_duplicate_contacts.py                nuevo, solo lectura
apps/mobile/src/api/openapi.json, schema.gen.ts             regenerados

apps/console/src/lib/backend/contacts.ts                    nuevo: searchContacts, getContact
apps/console/src/components/reservas/contact-field.tsx      nuevo: el campo con sugerencias (combobox accesible)
apps/console/src/components/reservas/services/booking-dialog.tsx      usa contact-field
apps/console/src/components/reservas/capacity/capacity-booking-dialog.tsx  ídem
apps/console/src/components/reservas/waitlist/add-waitlist-dialog.tsx      ídem
apps/console/src/components/reservas/capacity/walkin.tsx    ídem (teléfono opcional)
apps/console/src/components/reservas/context.tsx, reservas-view.tsx   ?new=1&contact= abre «Nueva cita»
apps/console/src/app/(console)/reservas/actions.ts          customer_id; buscar contactos
apps/console/src/components/inbox/contact-panel.tsx         «Crear cita»
apps/console/src/lib/backend/inbox.ts                       customer_id y can_book
apps/console/src/i18n/lanes/*.ts                            textos nuevos

# Parte B
apps/console/src/app/(console)/reservas/actions.ts, components/reservas/reservas-view.tsx   UI-3
apps/console/src/components/live/inbox-alerts.tsx, chime.ts                                   UI-4
apps/console/src/components/live/live-stream.tsx                                              UI-7
apps/api/src/nexus_api/services/improvement/performance.py                                    BE-3
apps/api/src/nexus_api/services/client_report.py                                              BE-4
apps/api/src/nexus_api/api/console/usage*.py (GET /console/usage/clients), app/(console)/usage/usage-v2.tsx   UI-5
apps/console/src/app/(console)/clients/[ref]/report/route.ts (sustituye page.tsx)            UI-6
apps/console/src/components/metrics/metrics-model.ts, conversations-section.tsx              UI-8
apps/worker/src/nexus_worker/jobs/handlers/agent_tests.py                                     CSO-1
apps/api/src/nexus_api/api/console/channels.py y las seis copias de los canales internos      cuota
apps/api/src/nexus_api/api/console/client_builder.py                                          constructor (tras el PR 81)
```

## Complejidad que hay que justificar

| Qué | Por qué | Lo más sencillo, descartado |
|---|---|---|
| `reservas.create` acepta `phone`, y se amplían `test_reservas_customer_axis` y `test_51` (de 31 a 32) y el validador | El criterio 4.4: el agente pide el teléfono si el contacto no lo tiene. Es el teléfono del propio cliente del turno, no un identificador de otro; el contacto sigue saliendo del contexto. Lleva su prueba de aislamiento (b). | Una herramienta `client.set_phone`: también tocaría el barrido, y obligaría al agente a dar dos pasos |
| El teléfono no verificado vincula WhatsApp | Decisión de Luis (2026-11-29), con el riesgo dicho en la spec. Sin ello, nadie podría confirmar ni aceptar un hueco desde WhatsApp. | Guardarlo solo para avisos: descartado por Luis |
| Coordinar las pestañas con `BroadcastChannel` y `navigator.locks` | UI-4 no se arregla dentro de una pestaña. | Un único «líder» de pestañas con reelección: más código para lo mismo |
| Ruta nueva `GET /console/usage/clients` | Facturación no tiene `clients:read`, pero sí ve Consumo (UI-5). | Abrir `listClients` a `usage:read`: daría a facturación más de lo que necesita |
