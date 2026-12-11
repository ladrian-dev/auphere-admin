# Modelo de datos: logs limpios (spec 096)

Esta spec no crea tablas ni migraciones. Sus «datos» son el seudónimo, su clave
y las listas cerradas que usa el procesador. Las listas viven en el código
(`nexus_api/core/log_pipeline.py`) y aquí; un test compara las dos.

Barrido de partida: 1.153 llamadas de log en `apps/{api,worker,channels,mcp}/src`,
553 nombres de argumento distintos y 47 llamadas con `**kwargs` (2026-12-07).

## 1. Campos con seudónimo

El procesador sustituye el valor entero por `p_<16 hex>` (contrato
[log-record.md](contracts/log-record.md) §4). Si el valor es una lista, cada
elemento.

| Campo | Lleva | Dónde hoy |
|---|---|---|
| `recipient` | Teléfono o BSUID del destinatario | `outbound.dispatcher.blocked_opt_out` (en claro) |
| `to` | Destinatario: teléfono o lista de correos | prueba de envío del panel (teléfono en claro), `email.py` (correos) |
| `phone` | Teléfono de una persona | dueño del negocio en el canal del dueño y en `backchannel_owners` |
| `owner_phone` | Teléfono del dueño (nombre nuevo) | sustituye al `from_phone` enmascarado de `owner_channel_flow.py:180` |
| `wamid` | Identificador de mensaje de WhatsApp (lleva el teléfono en base64) | 11 llamadas, webhook y consumidores de coexistencia |
| `provider_message_id`, `prior_provider_message_id`, `mid` | Ídem, o el del mensaje de TikTok, Instagram o Messenger (`mid` es el nombre de Meta; hoy ningún log lo usa) | despachador de salida, `owner_outbox`, mensajes directos |
| `provider_conversation_id` | Conversación del proveedor con una persona (TikTok; nombre nuevo) | sustituye a `conversation_id` en `webhooks/tiktok.py:129` |
| `external_customer_id` | Identificador de la persona en un sistema del negocio (nombre nuevo) | sustituye a `account` en `cobranza_reminder_cron.py:603` |
| `user_id`, `wa_id`, `psid`, `igsid`, `open_id`, `sender_id`, `customer_identifier` | Identificador de canal de la persona | hoy no se registran; se incluyen para que el día que alguien los escriba ya salgan bien |

**Normalización** antes del HMAC: un teléfono, solo sus dígitos; un BSUID
(`ES.100000000000000001`), tal cual; un identificador de Instagram, Messenger o
TikTok, tal cual; un `wamid`, el identificador entero.

### `thread_id`

Formato `tenant:{tenant_id}:channel:{channel_id}:user:{identificador}`
(`runtime/thread_id.py:13`). Se sustituye **solo lo que va detrás de
`:user:`**, en el campo `thread_id` y en cualquier texto donde aparezca (el
checkpointer lo mete en el mensaje de un `ValueError`, `checkpointer.py:64`). Los
otros cinco `thread_id` que se registran (QA, Companion, packs) no tienen
`:user:` y no cambian.

### Llamadas que hay que cambiar en origen

El procesador no puede arreglar lo que llega ya estropeado o con un nombre que
no dice lo que lleva:

| Sitio | Hoy | Pasa a |
|---|---|---|
| `direct_messages.py` (8) y `api/messages.py:56` | `to_masked=mask_phone(...)`, `normalised=` (deja 8 de 11 dígitos a la vista) | `recipient=<crudo>` |
| `owner_channel_flow.py` (7) | `phone=_mask_phone(...)` | `phone=<crudo>` |
| `owner_channel_flow.py:180` | `from_phone=<enmascarado>` | `owner_phone=<crudo>` |
| `webhooks/tiktok.py:174, 187, 209, 233, 271` | `message_id=<id de TikTok>` | `provider_message_id=` |
| `webhooks/tiktok.py:129` | `conversation_id=<id de TikTok>` | `provider_conversation_id=` |
| `webhooks/meta_social.py:107` | `detail=<mid o id de comentario>` | `provider_message_id=` |
| `cobranza_reminder_cron.py:603` | `account=<cuenta del deudor>` | `external_customer_id=` |
| `admin/auphere_channels.py:249, 389` | `phone=<número de Auphere>` | `channel_phone=` (exento) |
| `model_lifecycle.py:483` | `to=<etiqueta>` | `to_model=` |
| `main.py:89`; `partner_provisioning.py:152`; `admin/agent_configs.py:1123, 1137`; `whatsapp_health_cron.py:149` | `version=` (la del paquete, la de una configuración de agente, la de la Graph API) | `app_version=`, `config_version=`, `graph_version=` (research R10) |
| `runtime/pipeline.py:1596` | `raw=<respuesta cruda del clasificador>` (texto del modelo) | sin el texto: `raw_length=` |
| `services/email.py:175` | `body=<cuerpo de la respuesta de error del proveedor de correo>` | sin el cuerpo: `status=` y, si viene, el código de error del proveedor en `error_code=` |

## 2. Campos exentos de la red

La red de dígitos y de `wamid` no entra en estos valores: son identificadores
del propio negocio, de Meta o técnicos, y algunos tienen la misma forma que un
teléfono (el número del negocio **es** un E.164).

| Grupo | Campos |
|---|---|
| Del negocio en Meta y TikTok | `waba_id`, `phone_number_id`, `tenant_phone_number_id`, `connected_phone_number_id`, `business_id`, `identifier`, `identifiers`, `chosen_identifier`, `provider_identifier`, `display_phone`, `from_phone`, `channel_phone`, `account_id`, `catalog_id`, `media_id` |
| Técnicos | `timestamp`, `version`, `level`, `logger`, `request_id`, `trace_id`, `fbtrace_id`, `entry_id`, `new_entry_id`, `tenant_id`, `channel_id`, `conversation_id`, `message_id`, `turn_id`, `job_id`, `agent_id`, `partner_id` |
| Códigos | `code`, `error_code`, `meta_code`, `subcode`, `error.code` |

La lista es cerrada: añadir un campo exento es un cambio de este contrato, y la
prueba que compara la lista del código con esta tabla lo hace visible en la
revisión.

`event` **no** está exento (enmienda del 2026-12-08, al implementar): en las
líneas de `logging` estándar es el mensaje ya formateado, y puede llevar un
teléfono (`"enviado a %s"`). Los nombres de evento de structlog no llevan 8
dígitos seguidos, así que la red no les cambia nada.

## 3. Zonas sin texto

Variable de contexto `no_text_zone: bool`, falsa por defecto. Se abre con un
gestor de contexto en:

| Sitio | Qué cubre |
|---|---|
| `MCPRegistry.dispatch` | ejecución de la herramienta y validación de sus argumentos |
| `_dispatch_memory_tool` (`pipeline.py`) | la herramienta de memoria |
| el ayudante de `llm.call_complete` | toda llamada lógica al modelo: `_call_with_resilience`, `_routed`, los dos `astream_*` y las cinco llamadas directas a LiteLLM |

Dentro, `error.message` va vacío y `error.stack` solo con marcos y tipos. Al
salir, el gestor marca la excepción que atraviesa la zona, y la marca vale para
toda su cadena en cualquier log posterior.

## 4. El seudónimo y su clave

| Entidad | Atributos | A quién pertenece |
|---|---|---|
| Clave del seudónimo | `NEXUS_LOG_PSEUDONYM_KEY`, 64 caracteres aleatorios; secreto `nexus/<ws>/log-pseudonym` | Al entorno. No toca ninguna tabla ni la RLS |
| Seudónimo | `p_` + 16 hex | A nadie: no se guarda; se recalcula en cada línea |

Rotar la clave rompe la continuidad de los seudónimos desde ese momento; no hay
nada que migrar.

## 5. Riesgo que queda, a sabiendas

- Un nombre o una dirección dentro del texto de error de un proveedor (Amigable,
  WooCommerce) que se registre **fuera** de una zona sin texto, por ejemplo en
  un cron que llama a su cliente directamente. La red de dígitos no ve nombres.
  La segunda red es el Sensitive Data Scanner de A2.
- Un fallo de autenticación contra la base **dentro** de una zona sin texto
  (una herramienta que consulta la base) pierde su mensaje, y con él el texto
  `password authentication failed` que busca el filtro de métricas de prod
  (research R8). Es aceptable: el mismo fallo lo registran a la vez el pool de
  conexiones y los demás servicios fuera de cualquier zona, y el filtro los ve.
- El texto de una excepción que se guarda antes en una variable
  (`msg = str(exc)` y después `detail=msg`). **Enmienda del 2026-12-08**: el
  barrido (`test_096_log_calls_pass_no_exception_text.py`) ya ve el alias
  dentro del mismo cuerpo, también en varios pasos y en un campo de un objeto
  (`msg.last_error`). Encontró ocho llamadas así, que pasan a `error=exc`.
  Queda lo que cruza de una función a otra (un texto que se devuelve, o que
  se guarda en la base y se lee después) y el texto en el formato
  (`log.x("… %s", exc)`): fuera de una zona sin texto, eso solo lo cubre la red
  de dígitos.
- Los correos de usuarios de la consola y del panel (`console_user`, `email`,
  `operator`): son personas, pero no clientes finales, y no entran en esta spec.
- Un teléfono **con separadores** dentro de un texto libre (`+34 600 111 222`,
  `600.111.222`, `%2B34600111222`): la red solo ve dígitos seguidos
  (contrato §4.3). Aparecido en el `/cso` de T058 (2026-12-09), riesgo bajo:
  el código propio guarda E.164, Meta manda el `wa_id` sin separadores, los
  errores de Postgres se resumen y las herramientas y los modelos van en zona
  sin texto. Lo que queda es el texto de error de un tercero fuera de una
  zona. La segunda red es la de A2.
