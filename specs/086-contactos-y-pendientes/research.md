# Investigación: spec 086

Fase 0 de `/speckit-plan`, 2026-11-29, sobre `develop` `92363166`.
- **Cómo se hizo:** dos barridos de solo lectura del código, uno para la parte A y otro para la parte B, y comprobaciones a mano de lo que decidía el diseño.
- **Lo que decidió Luis:** está en `spec.md`, § Clarificaciones.
- **Formato de cada decisión:** la decisión, por qué y lo descartado.

## Parte A — el contacto

### R1. Dónde vive la regla para encontrar a una persona

- **Decisión.** En un servicio nuevo de la API, `nexus_api/services/contacts/identity.py`. Lo usan los cuatro sitios que hoy buscan cada uno a su manera:
  - el worker al recibir un mensaje (`upsert_customer`, `nexus_worker/persistence/messages.py:47`), que conserva su lógica de actualizar el contacto y solo delega la búsqueda;
  - Reservas (`contact_customer`, `services/reservations/core.py:384`);
  - la lista de espera (`api/console/lite/reservas.py:1346`);
  - el outbox de avisos (`_find_customer`, `streams/reservation_outbox_cron.py:213-220`).
- **Por qué.** El worker ya importa de `nexus_api` (`messages.py:19`), y el servidor MCP también (`servers/reservas/tools.py:56`), así que un único módulo sirve a todos. El orden es el que el worker ya probó en producción (spec 050, D2): BSUID; teléfono, en la columna `phone` o en el identificador; identificador. Lo que cambia es que el teléfono se compara normalizado (R2), y que cuando hay varias coincidencias gana siempre el más antiguo, también en Reservas, que hoy no ordena.
- **Descartado.**
  - Arreglar solo `contact_customer`: dejaría tres reglas y la futura pestaña Contactos heredaría la discrepancia.
  - Mover la regla al worker: Reservas y MCP tendrían que importar del worker para algo que es dato del cliente.

### R2. Cómo se compara un teléfono

- **Decisión.**
  - `phone_key(raw)`: solo las cifras, con al menos 7. Es el `phone_digits` de hoy, que pasa a este módulo.
  - `phone_forms(digits)`: el número y sus formas equivalentes. Hoy, solo México: `52` más 10 cifras equivale a `521` más esas 10.
  - La búsqueda compara con la columna `phone`, que guarda cifras sin `+` (`whatsapp_meta/webhook_adapter.py:614`), y con el identificador con y sin `+`, como hoy.
  - Lo que se guarda son las cifras tal cual llegan; la equivalencia actúa solo al comparar.
- **Por qué.** El fallo de México está visto (revisión del 2026-11-27). Una equivalencia equivocada juntaría a dos personas (garantía 8), así que solo entra la comprobada.
- **Descartado.**
  - `phonenumbers`: una dependencia nueva para resolver un solo caso.
  - Incluir Argentina (`54`/`549`) sin haberlo visto en datos: queda en Fuera de alcance de la spec.

### R3. A qué teléfono se le escribe a una persona

- **Decisión.** Una función, `nexus_api/services/contacts/reach.py` → `whatsapp_phone(session, customer, booking_phone=None)`. Mira, en este orden:
  1. el teléfono de la cita;
  2. el teléfono guardado del contacto;
  3. su identificador, **solo** si el contacto tiene alguna conversación de WhatsApp.

  La tercera regla es la de `quedate/accounts.py:255-277`, que ya funciona así; se extrae de ahí. La usan los sitios que hoy deciden por su cuenta: `automation.py:609-612`, el outbox, el `_contact` del MCP (`tools.py:182-187`) y el destinatario final de `streams/outbound.py:638-695`.
- **Por qué.** El identificador de Instagram o Messenger es un número de Meta: Meta los da como cifras. Hoy `_contact` lo convierte en `+cifras` y `phone_digits` lo da por bueno, porque no tiene tope de longitud. Leyendo el código, una cita del agente por Instagram acaba en una conversación de WhatsApp a ese número de Meta. No se ha visto en producción.
- **Descartado.**
  - Distinguir por la longitud del número: un PSID y un teléfono largo pueden tener la misma.
  - Una columna de canal en el contacto: el canal ya lo dicen sus conversaciones.

### R4. El teléfono que se pide vincula (decisión de Luis)

- **Decisión.** El teléfono que escribe el equipo, o que da el cliente al agente, se guarda en la columna `phone` del contacto si ese número no es ya de otro contacto (R1). A partir de ahí, la regla del worker hace que los mensajes de WhatsApp de ese número caigan en ese contacto. Si el número es de otro contacto, queda solo en la cita y no se dice de quién es.
- **Por qué.** Es lo que Luis eligió al planificar, a sabiendas del riesgo, que la spec deja escrito: confirmar o aceptar un hueco desde WhatsApp solo funciona si el WhatsApp está en el mismo contacto que la cita. Las herramientas de confirmar y de ofrecer usan el contacto del turno (`tools.py:807`, `:925`).

  Comprobado: la memoria del agente va por canal y persona (`make_thread_id(tenant, channel_id, user_id)`, `dispatcher.py:1361`), así que la conversación de Instagram no llega nunca a WhatsApp. Lo que sí queda al alcance son las citas y los datos de ese contacto.
- **Descartado** (las otras dos opciones de la pregunta):
  - guardarlo aparte, solo para avisos: sin respuesta posible desde WhatsApp, y sin pedir confirmación ni ofrecer huecos;
  - vincular solo el que escribe el equipo.

### R5. El aviso de Reservas, con la cita de un contacto ya conocido

- **Decisión.** El outbox sigue resolviendo a quién escribir por el teléfono (R3), pero con la regla única (R1), no con su `_find_customer`. Con un contacto de Instagram que ya tiene teléfono guardado:
  - R1 encuentra ese contacto por `phone`;
  - la conversación de WhatsApp se abre en él;
  - `outbound.py` escribe a su `phone`.

  Si la cita lleva un teléfono que es de otro contacto (criterio 2.6), el aviso va a ese otro contacto, como hoy.
- **Por qué.** El teléfono de la cita es el que el equipo escribió para avisar. Mandarlo al contacto elegido, que no tiene ese teléfono, escribiría al identificador de Meta.
- **Descartado.** Usar siempre el `customer_id` de la cita para el aviso: en el caso 2.6 escribiría a quien no tiene ese número.

### R6. Buscar contactos

- **Decisión.** Una ruta nueva, `GET /console/lite/contacts?q=&limit=`, en un router propio (`api/console/lite/contacts.py`).
  - **Permiso:** `lite_scope("inbox")`. Solo quien ve la Bandeja del cliente; los partners no la ven nunca (`core/client_auth.py:333-395`).
  - **Qué compara:** `ILIKE` sobre el nombre, el @usuario, el teléfono y el identificador (este último solo con forma de teléfono). Hacen falta al menos 2 caracteres, o 3 cifras si es un teléfono.
  - **Qué devuelve:** como mucho 8, los de actividad más reciente primero (`conversations.last_message_at`, índice `ix_conversations_tenant_last_message`). El resumen es `ContactSummary` ([contrato](contracts/contacts-api.md)).
  - **Ficha suelta:** `GET /console/lite/contacts/{id}`, para «Crear cita» desde la Bandeja.
- **Por qué.** Hay decenas o cientos de contactos por cliente, y un `ILIKE` acotado por `tenant_id` (`ix_customers_tenant_id`) sobra. Ya hay una búsqueda parecida en `inbox_view.py:296-355`, pero mira el texto de los mensajes y es de la Bandeja. Esta es del cliente: es la que reutilizará la pestaña Contactos.

  El resumen lleva `channels` como lista porque, con R4, un contacto ya puede tener conversaciones en Instagram y en WhatsApp.
- **Descartado.**
  - `pg_trgm`: es una extensión nueva y no hay volumen que la pida.
  - Reutilizar la búsqueda de la Bandeja: mezcla mensajes y contactos.

### R7. Crear una cita con un contacto elegido

- **Decisión.**
  - **Campos nuevos, opcionales:**
    - `NewBookingIn.contact.customer_id`;
    - `WaitlistIn.customer_id`;
    - `WalkinIn.customer_id`, más un `phone` opcional (hoy una llegada sin cita no lleva teléfono: `reservas_schemas.py:382-384`).
  - **Quién lo comprueba:** `create_booking` (`core.py:618-626`, que hoy lo acepta sin mirar) y `waitlist.join`, en el servicio y bajo la sesión del cliente.
  - **Las respuestas:**
    - un contacto que no existe o no es del cliente: `404 contact_not_found`, la misma respuesta en los dos casos;
    - un contacto sin teléfono y sin uno escrito: `422 phone_required` (salvo en las llegadas sin cita);
    - un teléfono que ya es de otro contacto: la cita sale bien, el teléfono no se guarda en el contacto y la respuesta lo dice (`phone_kept_on_booking: true`), para que la consola lo diga.
  - **Permiso:** mandar un `customer_id` exige también el módulo de Bandeja (`principal.has("inbox")`). Si no, `403`.
- **Por qué.** El servicio es el único sitio por el que pasan la consola y la app. Exigir la Bandeja impide que alguien que solo tiene Reservas use la ruta para leer contactos de la Bandeja.
- **Descartado.** Una ruta nueva de «cita para un contacto»: sería un segundo camino para lo mismo (un flujo por concepto).

### R8. «Crear cita» desde la Bandeja

- **Decisión.**
  - **En la API:** el detalle de la Bandeja devuelve el `customer_id` del contacto (`ContactDetailOut`, `lite/inbox.py:166-174`; hoy no sale) y si el cliente tiene Reservas.
  - **En la consola:** el panel enlaza a `/reservas?new=1&contact={customer_id}`. Reservas lee esos dos parámetros, pide la ficha (R6) y abre «Nueva cita» con el contacto elegido. Hoy el overlay solo admite `{date, time, staffId}` (`components/reservas/context.tsx:42-46`).
  - **En la app Auphere Customers:** se queda como está. Crea citas con nombre y teléfono, y R1 la protege de los duplicados.
- **Por qué.** El enlace va por la URL, como el que ya existe de una reserva a la Bandeja (`booking-detail.tsx:229`). La app tiene su propio cliente, escrito a mano (`apps/mobile/src/api/reservas.ts`), y cambiarla es otro trabajo. Su OpenAPI sí cambia, porque cambian esquemas de `/console/lite`; hay que regenerarlo (`export_openapi.py` y `pnpm gen`).

### R9. El agente pide el teléfono

- **Decisión.**
  - **El campo:** `CreateInput` (`servers/reservas/schemas.py:179-197`) gana `phone: str | None`, el teléfono **del propio cliente del turno**.
  - **Si falta:** cuando el contacto no tiene teléfono al que escribir (R3) y no viene uno, la herramienta no reserva y devuelve `phone_required`, con un texto para que el agente lo pida.
  - **Si viene:** R4. Se guarda en el contacto del turno si nadie lo tiene; si no, queda solo en la cita. La respuesta al modelo es la misma en los dos casos.
  - **De paso:** el canal de la cita deja de ir fijo a `whatsapp` (`tools.py:657`) y pasa a ser el de la conversación del turno, que se resuelve en el servidor.
- **Por qué.** El argumento no es un identificador de cliente: el contacto sigue saliendo del contexto (`current_customer_or_refuse`, garantía 8). Aun así hay que tocar tres comprobaciones:
  - **`tests/isolation/test_reservas_customer_axis.py:30-61`:** prohíbe `phone` en `reservas.*`; se permite solo en `reservas.create`, con su justificación.
  - **`test_51` (`END_CUSTOMER_AXIS` y `LEGIT_CUSTOMER_ARGS`):** el techo pasa de 31 a 32.
  - **El validador de la spec del agente (`services/agent_spec/validator.py:80-90`):** sin cambiarlo, el constructor escondería `reservas.create`.

  Va en Complexity Tracking, con una prueba de aislamiento nueva: el teléfono solo escribe en el contacto del turno, y reclamar uno ajeno responde igual y no se lo queda.
- **Descartado.** Un `client.set_phone` aparte: sería una herramienta nueva que también tocaría el barrido, y obligaría al agente a dar dos pasos.

### R10. Los mensajes que entran, con la regla nueva

- **Decisión.** `upsert_customer` usa la búsqueda de R1. Con eso, un contacto creado desde la agenda con `52…` recibe los mensajes de WhatsApp de `521…`. La prueba de aislamiento entra por la puerta real, el despachador del worker con un evento de WhatsApp, no llamando a la función:
  - dos números que no son formas del mismo nunca caen en el mismo contacto;
  - `52` y `521` sí caen en el mismo.
- **Por qué.** Es la pieza con más riesgo (garantía 8), y va en una fase propia que se puede fusionar sola, después de la parte B y de la agenda.

### R11. Contar los duplicados

- **Decisión.** Un guion de solo lectura, `apps/api/scripts/count_duplicate_contacts.py`, siguiendo el patrón de `release_out_of_audience_waits.py`: recorre los clientes con `tenant_scoped_session` y no escribe nada. Por cada cliente cuenta los grupos de contactos que comparten la clave de teléfono de R2. La salida es una tabla con el `tenant_id`, el slug y el número de grupos. No se enseña a los partners.
- **Por qué.** Luis pidió contarlos para decidir con datos. Un guion basta: no hace falta pantalla.

## Parte B — los pendientes

| # | Decisión | Dónde | Patrón que se copia |
|---|---|---|---|
| UI-3 | La acción distingue no tener sesión (`401 session_expired`) de no tener Reservas (`403`). Con 401, Reservas lleva a `/login?from=/reservas…`. Con 403, cambia los datos por «Ya no tienes acceso a Reservas», en vez de enseñarlos marcados como viejos. | `reservas/actions.ts:48-52,102-108`; `reservas-view.tsx:108,188` | `resolvePrincipal` ya distingue `anonymous` (`lib/principal.ts:44-50`); el `guard` de la Bandeja (`inbox-view.tsx:150-153`) |
| UI-4 | Coordinar las pestañas con `BroadcastChannel("nexus-inbox")`. Cada pestaña anuncia la conversación que tiene abierta y a la vista, y lo renueva cada 10 s. El sonido de cada `message_id` lo pide la primera pestaña que consigue `navigator.locks` con `ifAvailable`; si no hay locks, se usa una marca en `localStorage`. Si alguna pestaña tiene esa conversación a la vista, no suena. | `live/inbox-alerts.tsx:12-16,30-44`, `chime.ts` | Los eventos `storage` de `companion/client.ts:88-100`. El evento trae `message_id` (`inbox_stream.py:63-68`) |
| UI-7 | `later()` gana una espera máxima de 2 s: en una ráfaga continua, el contador se actualiza al menos cada 2 s. | `live/live-stream.tsx:61-64` | No hay ninguno en el repo; se hace dentro de `later()` |
| BE-3 | El freno cuenta como «la tomó una persona» solo con `outcome = "handed_off"`, en las dos consultas. Los otros desenlaces auditados son `retried` y `grader_fallback`. El `handed_off` ya deja un `escalated` con `booking_unbacked` (`pipeline.py:2568-2580`), así que el filtro no pierde nada. | `improvement/performance.py:81-82,170-184,419-451` | `assemble_incidents` (`:364`) |
| BE-4 | `_agenda` mira `ClientAccess.reservas_on`. | `services/client_report.py:420-424` | `_autoclose` en el mismo fichero (`:491-499`) |
| UI-5 | Ruta nueva `GET /console/usage/clients` (`usage:read`) con la referencia y el nombre de los clientes del partner. La consola saca de ahí las opciones, y el cliente de la URL siempre está entre ellas. `listClients` exige `clients:read`, que facturación no tiene. | `usage/usage-v2.tsx:63,78-80,113`; `money/spend-by-day.tsx:59-65` | El resumen de dinero ya da los nombres de los clientes a `usage:read`, así que no se expone nada nuevo |
| UI-6 | La página de redirección pasa a ser un `route.ts`: los manejadores de ruta no pasan por el layout. Comprueba la sesión y `usage:read` y lleva a `/usage?client=`; sin sesión, a `/login`. | `clients/[ref]/report/page.tsx` | `app/connect/whatsapp/[token]/route.ts`; la sesión, como en `app/api/billing/charges/[id]/invoice/route.ts:19-20` |
| UI-8 | Los formateadores de días toman el `locale`, como los demás de `metrics-model.ts`. | `metrics-model.ts:110-131,146-152`; `conversations-section.tsx:132,140` | `metrics-model.ts:97,156,182,186` |
| CSO-1 | `_version_prompt` filtra además por `AgentConfig.agent_id == run.agent_id`. Una prueba de aislamiento con dos negocios captura lo que recibe el juez y comprueba que no hay nada del otro. | `jobs/handlers/agent_tests.py:409-427`; prueba nueva en `tests/isolation/` | `tests/integration/builder/test_the_judge_sees_what_the_agent_knows.py:88-110`; los dos negocios, como en `test_063_builder_foreign_names.py` |
| Cuota | `channels_overview` usa `count_connected_channels`. Usan `INTERNAL_PROVIDERS` de `channel_quota` las seis copias de la lista de canales internos: `services/agents.py:44`, `agent_publish.py:148`, `lite/usage.py:278`, `agent_spec/review.py:390`, `inbox_view.py:47` y `console_traffic.py:17-22`. | ídem | `services/channel_quota.py` (PR 78) |
| Constructor | La pasada completa reutiliza un trabajo `client_builder` vivo y sin `input.only`, con un candado de dos claves (`'builder-full'`, tenant), como hace la 084 con «Sugerir otra». | `api/console/client_builder.py:47-58` | PR 81 (spec 084), mismo fichero |

**El orden con el PR 81.** El PR 81 (084) toca `client_builder.py`. Si se fusiona antes, esta fase se rehace sobre él con su mismo patrón. Si entra antes la 086, la 084 se rebasa. Lo previsto es que la 084 entre primero, después del PR 77.

## Lo que queda abierto

Nada que bloquee el diseño. Dos medidas quedan para staging: cuántos duplicados hay por cliente (R11) y que la búsqueda tarda lo mismo con el cliente más grande de prod.

## CE-007 — Lo que necesitará la pestaña Contactos y lo que ya cubre esta spec

La pestaña Contactos (el CRM integrado que Luis quiere más adelante) se monta sobre lo que deja la 086.

| Necesidad de la pestaña | ¿Lo cubre la 086? | Pieza |
|---|---|---|
| Listar los contactos del cliente, ordenados por actividad | Casi: la búsqueda ordena por actividad, pero exige un texto de al menos 2 caracteres. Hace falta una variante sin `q` y con paginación por cursor. | `services/contacts/search.py` |
| Buscar por nombre, teléfono o @usuario | Sí | `GET /console/lite/contacts` |
| La ficha: nombre, canales, teléfono, @usuario, última actividad | Sí | `ContactSummary`, `GET /console/lite/contacts/{id}` |
| Saber que es la misma persona en dos canales | En parte: un contacto con teléfono guardado ya recibe su WhatsApp. Vincular dos contactos que ya existen lo decide Luis. | `identity.find_person`, `attach_phone` |
| Por dónde escribirle (recordatorios personalizados) | Sí, para WhatsApp | `reach.whatsapp_phone` |
| Sus citas | No: hay que añadir las citas por `customer_id` a la ficha. | `reservations.customer_id` (ya existe) |
| Sus conversaciones | No: hay que añadir sus conversaciones a la ficha (la Bandeja ya las tiene por contacto). | `conversations.customer_id` (ya existe) |
| Notas y etiquetas del equipo | No: hoy viven en el panel del contacto de la Bandeja (spec 030, R13). Al pasar a la ficha, el permiso debe seguir siendo el de la Bandeja. | — |
| Duplicados que ya existen | Contados, no unidos | `services/contacts/duplicates.py` |
| Quién puede verlo | Sí: quien ve la Bandeja del cliente (`lite_scope("inbox")`), nunca un partner | — |

**Conclusión.** La búsqueda, la ficha y las dos reglas sirven tal cual. A la pestaña le faltarán tres cosas, todas aditivas, sin cambiar el contrato de la 086:
- listar sin `q` y con cursor;
- las citas y las conversaciones en la ficha;
- llevar las notas y las etiquetas a la ficha.
