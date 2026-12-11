# Contrato — eventos de cierre (spec 096)

Catálogo de los cinco eventos del Requisito 7. Lo barre
`tests/isolation/test_096_closing_events.py` con las reglas del catálogo de la
garantía 6 (`specs/047-la-fabrica-de-agentes/contracts/events.md` §5), usando
el mismo escáner (`tests/isolation/_event_sweep.py`):

- el nombre del evento aparece como literal en la llamada;
- ninguna emisión pasa `**kwargs`;
- solo lleva los campos declarados aquí;
- ningún campo de texto libre (`text`, `body`, `args`, `arguments`,
  `messages`, `result`, `payload`, `prompt`, `response`…);
- `tenant_id` va como argumento explícito donde la columna «Negocio» dice
  «siempre».

El resultado va en `outcome`, con valores de una lista cerrada. Los fallos
llevan el objeto `error` de [log-record.md](log-record.md) §2. Donde una tabla
declara `error`, la llamada puede pasar los argumentos `error`, `error_kind` y
`error_code` (log-record §2), y el barrido los admite los tres.

## 1. `inbound.outcome`

Uno por mensaje entrante que llega al worker, cuando se decide su destino.
Servicio: `runner`. Negocio: siempre (el de la entrada del stream, también con
`tenant_unknown`).

| Campo | Cuándo | Valor |
|---|---|---|
| `tenant_id` | siempre | UUID |
| `message_id` | siempre que se guardó (no con `tenant_unknown` al guardar) | UUID del mensaje guardado |
| `channel_id` | si se conoce | UUID |
| `conversation_id` | si se conoce | UUID |
| `turn_id` | con `turn` o `gated` | UUID |
| `agent_id` | con `turn` o `gated`, si el número tiene agente | UUID (lo llevaba `inbound.persisted`, garantía 6 de la 047) |
| `provider` | si se conoce | el `provider` del canal: `meta`, `meta_instagram`, `meta_messenger`, `tiktok` |
| `outcome` | siempre | ver abajo |
| `reason` | con `gated` y `no_turn` | código de la lista |
| `waiting_reason` | con `gated`, si la conversación queda esperando | código |
| `has_target` | con `no_turn` de `edit` o `delete` (spec 102) | bool: si el mensaje original apareció en la conversación |

| `outcome` | Significa | `reason` |
|---|---|---|
| `turn` | Entró en un turno que el agente procesa | — |
| `gated` | La puerta de admisión no dejó pasar el turno | `not_admin`, `tenant_inactive`, `channel_paused`, `channel_problem`, `send_only_channel`, `agent_unpublished`, `no_agent`, `agent_paused`, `human_takeover`, `wallet_empty`, `llm_proxy_unavailable`, `budget_hard_limit` |
| `duplicate` | Ya estaba guardado (mismo identificador del proveedor) | — |
| `no_turn` | Se guarda sin turno | `opted_out`, `reaction`, `edit` (edición, con o sin original), `delete` (borrado) — los dos últimos, spec 102 |
| `tenant_unknown` | El negocio o la conversación no existen | — |

**Un turno que se reintenta** (mismo `turn_id`) vuelve a decidir el destino de
sus mensajes y lo vuelve a escribir: se cuenta por `message_id` distinto. Una
entrega repetida del stream escribe `duplicate` y, si su turno no había
corrido, después `turn` o `gated`.

**Sustituye a:** `pipeline.skipped.<motivo>` (los de la puerta y
`tenant_unknown`) e `inbound.persisted`. El `pipeline.skipped.llm_proxy_unavailable`
en error pasa a `llm_proxy.unavailable`, también en error: es el detalle de un
fallo de configuración del despliegue, no el destino del mensaje. La fila de `inbound.persisted` del
catálogo de la 047 queda con una nota: ya no se emite.

**Los tres finales de turno** que hoy salen por el mismo camino no son el
destino de un mensaje, sino cómo acabó un turno que ya entró:

- `llm_failed` y `handoff` pasan a un campo `outcome` (`replied`, `llm_failed`,
  `handoff`) del evento `pipeline.run.done` que ya existe, con el motivo con
  que la conversación pasa a una persona en `reason`;
- la spec 102 añade a `pipeline.run.done`:
  - `silent`: el agente calló; `reason` lleva `closing` o `unreadable_repeat`;
  - `discarded`: el borrador se descartó porque el cliente siguió escribiendo;
    `reason` lleva `new_message`, `edit` o `delete`, y el campo `streak` el
    contador de descartes seguidos después de este;
  - `gated_mid_turn`: una persona o una pausa llegó durante el turno; `reason`
    lleva `human_takeover` o `paused`;
  - y dos eventos propios, que no son de cierre: `turn.discarded` (motivo y
    contador, sin texto) y `turn.silence_decision`, uno por turno en que se
    pidió `silent` al clasificador (modo `shadow` u `on`), con `mode`,
    `silent`, `vetoed`, `veto` (`media`, `question`, `unreadable` o nulo) y
    `applied`, también con `silent=false`. Sus campos están en
    `specs/102-cuando-responder/contracts/events.md`;
- `turn_failed` ya lo cuenta `turn.failed`, que se queda como está.

**Fuera:** los descartes del webhook antes de encolar (`webhook.*.dedupe_*`,
`channel.unresolved_event`…) son del webhook, no del mensaje, y se quedan con
sus eventos.

## 2. `outbound.outcome`

Uno por mensaje saliente del despachador (`streams/outbound.py`) cuando queda
enviado o falla para siempre. Servicio: `egress`. Negocio: siempre.

| Campo | Cuándo | Valor |
|---|---|---|
| `tenant_id` | siempre | UUID |
| `message_id` | siempre | UUID |
| `channel_id` | si se conoce | UUID |
| `provider` | si se conoce | el `provider` del canal: `meta`, `meta_instagram`, `meta_messenger`, `tiktok` |
| `kind` | si se conoce | `text`, `template`, `media`, `reaction` |
| `template` | con plantilla | nombre de la plantilla |
| `attempts` | siempre | entero |
| `latency_ms` | con `sent` | desde que se creó la fila |
| `provider_message_id` | con `sent` | seudónimo (lleva el teléfono dentro, ver log-record §4) |
| `outcome` | siempre | ver abajo |
| `error` | con un fallo del proveedor | `kind`, `code` (código de Meta o estado HTTP), `message` |
| `meta_subcode`, `fbtrace_id` | con un fallo del proveedor que los trae | el subcódigo y la traza de Meta, para diagnosticar un rechazo y abrirle un caso (los llevaba `meta_social_refused`) |

| `outcome` | Sustituye a |
|---|---|
| `sent` | `outbound.dispatcher.sent` |
| `blocked_membership` | `outbound.dispatcher.blocked_membership` |
| `code_expired` | `outbound.dispatcher.code_expired` |
| `no_channel` | `outbound.dispatcher.no_channel_for_conversation` |
| `unsupported_channel` | — (hoy no deja rastro) |
| `no_whatsapp_phone` | `outbound.dispatcher.no_whatsapp_phone` |
| `unsupported_provider` | `outbound.dispatcher.unsupported_provider` |
| `window_closed` | `outbound.dispatcher.meta_window_closed` |
| `opted_out` | `outbound.dispatcher.blocked_opt_out` (que además escribía el teléfono en claro en `recipient`) |
| `media_storage_failed` | `outbound.dispatcher.media_storage_failed` |
| `internal_marker` | — (nuevo, bug `ubicacion-sale-como-texto`, 2026-12-10). El texto de la fila es una marca interna (`[location:…]`, `[audio]` sin su archivo…) y no sale hacia el cliente |
| `token_revoked` | — (hoy solo `meta_social_needs_attention`, sin negocio ni mensaje) |
| `refused` | `outbound.dispatcher.meta_social_refused` (que no llevaba `tenant_id`) |
| `unsupported_capability` | `outbound.dispatcher.unsupported_capability` |
| `failed_no_retry` | `outbound.dispatcher.permanent_failure_no_retry` |
| `failed_retries_exhausted` | `outbound.dispatcher.permanent_failure` |
| `human_takeover` | — (nuevo, spec 102). Una respuesta del agente pendiente con la conversación ya tomada por una persona: no sale. Va en `info`, como las demás reglas que se cumplen |
| `paused` | — (nuevo, spec 102). Lo mismo, con el agente, el canal o el cliente en pausa. En `info` |

**Se quedan:** `picked_up`, `template_send`, `retry`, `batch` y los eventos
del bucle. `sent` significa que el proveedor aceptó el mensaje; un fallo que
Meta comunica después llega por el webhook de estados
(`webhook.meta.status_update`), que se queda como está.

**Fuera:** los envíos que no pasan por este despachador (pruebas de envío del
panel y de la consola, la respuesta al canal del dueño, `owner_outbox`, los
avisos a operadores). No son mensajes a clientes finales.

## 3. `tool.call_complete`

Uno por llamada a una herramienta, al volver de `MCPRegistry.dispatch`
(`apps/mcp/src/nexus_mcp/registry.py`), que es por donde pasan las del canal,
las de los turnos programados, las del cron de recordatorios y las de Composio;
y al volver de la herramienta de memoria del pipeline. Servicios: `runner`,
`scheduler`. Negocio: siempre.

| Campo | Cuándo | Valor |
|---|---|---|
| `tenant_id` | siempre | UUID |
| `tool` | siempre | nombre de la herramienta |
| `outcome` | siempre | `ok`, `error`, `not_in_whitelist`, `unknown_tool`, `dry_run` |
| `duration_ms` | siempre | entero |
| `error` | con `error` | `kind` y `code`; **sin `message`** (zona sin texto) |

`turn_id`, `conversation_id` y `channel_id` llegan del contexto del turno
(Requisito 2), no como argumento.

**Sustituye a:** `tool.error` (pipeline) y `tool.run_failed` (registro), que
hoy se escriben los dos por el mismo fallo.

**Se quedan:** `tool.approval` (la herramienta no llega a ejecutarse) y
`tool.whitelist_violation` (es una señal de seguridad, no el cierre de una
llamada).

**Fuera:** las herramientas de Companion, que tiene sus propios eventos y que
sustituye el asistente Auphi.

## 4. `cron.run_complete`

Uno por pasada de cada tarea periódica del `scheduler`, escrito por el bucle
común `run_periodic` (ver `plan.md`). Servicio: `scheduler`; también `api` para
`isolation-event-drainer`, que la API arranca en su propio proceso (research
R15, nota 3: un `ok` cada 300 s por réplica, 288 líneas al día). Negocio: no lleva
(una pasada recorre todos los negocios; las líneas de cada negocio dentro de la
pasada llevan el suyo por el Requisito 2.3).

| Campo | Cuándo | Valor |
|---|---|---|
| `cron` | siempre | nombre de la tarea en el arranque del worker (`reminder-cron`…) |
| `outcome` | siempre | `ok`, `failed` |
| `passes` | siempre | 1, o cuántas pasadas buenas agrupa (criterio 7.5) |
| `duration_ms` | siempre | la de la pasada; agrupadas, la más larga |
| `counts` | si la pasada los da | objeto de enteros (`sent`, `expired`, `fired`…) |
| `error` | con `failed` | objeto `error` completo |

Agrupación (criterio 7.5): una tarea que corre más a menudo que cada 300 s
escribe un evento `ok` cada 300 s con todas sus pasadas buenas desde el
anterior (`counts` sumados), y un evento `failed` por cada pasada fallida en el
momento. Con 300 s o más, un evento por pasada.

**Sustituye a:** `<cron>.tick`, `<cron>.swept`, `<cron>.tick_failed`, `.ok`,
`.done`, `.pass`, `.tick_done` y los demás cierres de pasada con nombre propio.

**Se quedan:** `<cron>.start`, `<cron>.stopped` y los eventos de detalle de
cada negocio o elemento (`.tenant_failed`, `.reminded`…).

**`continuous_eval_cron.run_complete` se queda:** cuenta una evaluación de un
agente, no una pasada.

## 5. `llm.call_complete`

Uno por llamada lógica al modelo: cuando acaba bien a la primera, cuando acaba
bien con otro modelo de la lista y cuando agota todos los intentos. Ya existe;
cambia de sitio (de cada intento a la llamada entera) y gana campos. Servicios:
`runner`, `scheduler`, `api` (constructor y evaluaciones). Negocio: cuando lo
haya (la comprobación de LiteLLM al arrancar no tiene), siempre como argumento
literal, aunque sea `None`, porque el control de `test_49` lo busca.

| Campo | Cuándo | Valor |
|---|---|---|
| `tenant_id` | siempre (literal) | UUID o nulo |
| `role` | siempre | papel de la llamada (`classify`, `respond`…) |
| `task` | si lo hay | tarea del router |
| `provider` | siempre | `anthropic`, `openai`… (`provider_of(model)`) |
| `model` | siempre (literal) | el último modelo intentado |
| `outcome` | siempre | `ok`, `fell_back`, `exhausted`, `failed` |
| `attempts` | siempre | intentos totales, sumando todos los modelos |
| `elapsed_ms` | siempre | de la llamada entera |
| `has_tools` | siempre | booleano |
| `prompt_tokens`, `completion_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` | siempre | enteros del intento que respondió; 0 si no hubo |
| `error` | con `exhausted` o `failed` | `kind` y `code` del último error; **sin `message`** |

`failed` es para las llamadas de un solo intento (los flujos de Companion y las
llamadas directas a LiteLLM) que no responden.

**Sustituye a:** `llm.all_attempts_exhausted`, y al `llm.call_complete` por
intento que escribía `_record_call`.

**Se quedan:** `llm.attempt_failed` (uno por intento fallido; lo comprueba
`test_response_model_is_served.py`), `llm.cooldown`, `llm.retention_refused` y
`llm.route_decision` (la decisión del router, catálogo de la 047).

Las cinco llamadas que hoy van directas a LiteLLM sin pasar por el cliente del
worker (`multimodal/processor.py`, `evals/judge.py`, `test_agent/service.py`,
`prompt_improver/service.py`, `core/litellm_smoke.py`) pasan a escribirlo con
el mismo ayudante.
