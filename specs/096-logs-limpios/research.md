# Investigación: logs limpios (spec 096)

Fase 0 del plan. Cada decisión dice qué se eligió, por qué y qué se descartó.
Leído en el código de `develop` c64d2439 y en AWS (cuenta 793033583982,
eu-south-2) el 2026-12-07.

## R1. Una sola cadena de procesadores para la API y el worker

**Hoy.** `apps/api/src/nexus_api/logging.py` y
`apps/worker/src/nexus_worker/logging.py` son dos copias de la misma cadena:
`merge_contextvars → add_log_level → TimeStamper → format_exc_info → JSON`. Las
líneas de `logging` estándar (uvicorn, SQLAlchemy, asyncpg, httpx) no pasan por
ella: salen con `format="%(message)s"` tal cual.

**Decisión.** Un módulo nuevo, `nexus_api/core/log_pipeline.py`, construye la
cadena y lo llaman las dos `configure_logging()`. La cadena queda así:

```
merge_contextvars → add_log_level → TimeStamper → add_version
  → error_fields (sustituye a format_exc_info)
  → coerce_values → pseudonymize (campos conocidos) → mask_identifiers (red)
  → JSONRenderer | ConsoleRenderer (dev)
```

`coerce_values` convierte a texto todo valor que no sea `str`, `int`,
`float`, `bool`, `None`, lista o diccionario (excepciones, modelos de Pydantic,
dataclasses, UUID) **antes** del seudónimo y de la red. Sin ese paso, el
renderizador JSON los convertiría después, con `default=str`, y su texto
saldría sin pasar por la red.

Un `Decimal` es la excepción: es un importe y pasa a `float`. Convertido a
texto, la red lo tomaría por un teléfono, y el renderizador JSON lo escribiría
entre comillas.

Las líneas de `logging` estándar pasan por la misma cadena con
`structlog.stdlib.ProcessorFormatter` en el manejador raíz: si no, un
`asyncpg` o un `uvicorn.error` que repita un teléfono se saltaría el seudónimo.

**Por qué.** Un flujo por concepto: dos copias divergen (la de la API ya tiene
el filtro de acceso y la del worker no). Y la red del criterio 1.5 no sirve si
hay líneas que no pasan por ella.

**Descartado.** Arreglar cada `configure_logging()` por separado; enmascarar en
FireLens o en Datadog (eso es la red de A2, no el arreglo en origen que pide la
spec).

## R2. El seudónimo

**Decisión.** `p_` + los 16 primeros caracteres hexadecimales de
`HMAC-SHA256(clave, identificador normalizado)`. El identificador se normaliza
quitando el `+` y todo lo que no sea dígito cuando es un teléfono; el BSUID de
WhatsApp (`ES.1000…`, el identificador que Meta da a quien no comparte su
número) y los de Instagram, Messenger y TikTok se usan tal cual. La misma función sirve al criterio 1.1
(campos conocidos) y al 1.5 (la red sobre el texto), así que el `wa_id` de un
campo y el mismo número dentro del mensaje de un error dan el mismo seudónimo.
Lo mismo con un BSUID: la red lo reconoce por su prefijo de país (`ES.`) y
calcula sobre el BSUID entero, no sobre sus dígitos.

64 bits bastan: con millones de personas la probabilidad de que dos compartan
seudónimo es despreciable, y un valor corto se lee y se copia.

**El identificador del mensaje de Meta también lleva el teléfono.** Un `wamid`
es `wamid.` seguido de base64, y dentro va el número en claro: el del fichero
de pruebas, `wamid.HBgLMzQ2MDAxMTEyMjIVAgASGBQzQTdC`, se decodifica como
`\x1c\x18\x0b34600111222…`. Hoy se registra en `provider_message_id`
(`outbound.dispatcher.sent`). Es el teléfono en una forma reversible y sin
clave que ningún barrido de dígitos ve. Por eso:

- los campos que llevan identificadores de mensaje del proveedor
  (`provider_message_id`, `wamid`, `mid`) entran en la lista de campos con
  seudónimo (`data-model.md` §1), con el identificador entero como entrada;
- la red sustituye además cualquier `wamid.` seguido de base64 dentro de un
  texto;
- el `message_id` propio (UUID) sigue en claro: es lo que se usa para unir
  líneas del mismo mensaje.

**Descartado.** SHA-256 sin clave (un teléfono tiene tan pocos valores
posibles que se invierte por fuerza bruta en minutos); un seudónimo por negocio
(la spec explica por qué no); cifrado reversible (nadie necesita volver al
número desde un log, y una clave que descifra es un riesgo más).

## R3. La clave del seudónimo

**Hoy.** Los secretos de aplicación están en `nexus/<ws>/app` (un JSON que Luis
carga a mano) y entran en todos los servicios por `valueFrom`, con la lista
`app_secret_keys` **compartida por los dos workspaces**
(`infra/terraform/20-services/variables.tf:75`). El despliegue no aplica
Terraform: reutiliza las definiciones de tarea con la etiqueta móvil y fuerza
un despliegue nuevo (`.github/workflows/deploy-staging.yml:160`).

**Decisión.** Un secreto propio por entorno, `nexus/<ws>/log-pseudonym`, con
el valor en texto plano (no un JSON), así que el `valueFrom` apunta al secreto
entero, como el de `LITELLM_PROXY_VIRTUAL_KEYS` (`taskdefs.tf:174`):

- lo crea Luis con un comando que genera el valor en su máquina
  (`openssl rand -hex 32`, 64 caracteres) y lo pasa directo a
  `create-secret`, sin imprimirlo; nadie lo ve;
- Terraform lo lee con un `data` (como los tres secretos de Datadog del paso 0)
  y lo inyecta por `valueFrom` en las cinco tareas de las imágenes `api` y
  `worker` y en la de migración, con su permiso en el rol de ejecución;
- el valor no pasa nunca por el estado de Terraform.

En código, `Settings.log_pseudonym_key` con un valor fijo de desarrollo, y un
validador que **falla el arranque** si `environment` es `staging`, `production`
o `prod` y la clave falta o es la de desarrollo (criterio 1.6). Lista explícita,
no «todo lo que no sea `dev`»: la tubería arranca con `NEXUS_ENVIRONMENT=ci`
(`ci.yml:73`) y debe seguir con la clave de desarrollo. Las tareas llevan
`staging` o `production` (`taskdefs.tf:50`); `prod` lo acepta `is_prod`
(`config.py:758`). El validador actual, `_forbid_dev_secrets_in_prod`
(`config.py:798`), solo mira `is_prod`, y `is_dev` es cierto en staging: esta
comprobación no puede usar ninguno de los dos.

**Por qué no en `nexus/<ws>/app`.** Añadirla obliga a bajar y volver a subir a
mano el JSON con todas las credenciales, y por la lista compartida obligaría a
tenerla también en prod antes de cualquier `apply` de prod.

**Orden en cada entorno.** Primero el secreto con su valor; después el `apply`
de `20-services` que añade el `valueFrom`; después el despliegue de la imagen
con el validador. Al revés, ECS no arranca la tarea (un `valueFrom` sin valor)
o el validador la tumba.

## R4. `http.request`

**Hoy.** `LoggingContextMiddleware` (`core/logging_context.py:63`) liga
`request_id`, `method` y la ruta concreta sin tokens (`path`) al contexto de
cada log de la petición. La línea de acceso es la de uvicorn en texto
(`Dockerfile:144`, sin `--no-access-log`), con el filtro `RedactAccessLog`.
OpenTelemetry ya pone `http.route` en el span. Las comprobaciones de salud son
`/health`, `/health/live` (la del contenedor, cada 30 s), `/health/ready` (la
del ALB) y `/health/workers` (`health.py:62-90`).

**Decisión.** El mismo middleware escribe `http.request` al final de cada
petición, con `http.method`, `http.route` (la plantilla de
`request.scope["route"].path`, que existe tras el enrutado), `http.status_code`
y `duration_ms`. Sin ruta casada, `http.route` vale `unmatched`. Una excepción
no controlada se registra con estado 500 y se vuelve a lanzar. Las rutas de
salud con estado < 400 no escriben nada. La línea de acceso de uvicorn se apaga
(`--no-access-log` en el `CMD` y el logger `uvicorn.access` a `WARNING`, por si
alguien arranca sin el flag).

El contexto de la petición **sigue** llevando `method` y `path` (sin tokens)
para el resto de logs, y `RedactAccessLog` sigue puesto: los fija la prueba de
aislamiento de la spec 052 (`test_tokens_stay_out_of_request_logs.py`), y
quitarlos no aporta nada. Solo `http.request` los suelta del contexto antes de
escribirse (`unbind_contextvars("method", "path")`), para no heredar la ruta
concreta (criterio 3.2).

Las versiones `/v1` y `/v2` no son sub-aplicaciones montadas:
`mount_versioned` (`api/versioning.py:88`) hace `include_router` con prefijo,
así que la ruta de cada una ya incluye su versión y no se confunden (CE-004).

**Descartado.** Leer la ruta del span de OpenTelemetry (solo existe si el SDK
está encendido); una ruta enmascarada con expresiones regulares (la plantilla
es exacta y gratis).

## R5. Campos de error

**Decisión.** El procesador `error_fields` sustituye a `format_exc_info` y
escribe un objeto anidado `error` con `kind`, `message` y `stack`:

- con `exc_info` (o `log.exception`): `kind` es el nombre cualificado del tipo,
  `message` es `str(exc)` y `stack` la traza completa;
- con un argumento `error=` que es una excepción: lo mismo, con `stack` vacío;
- con `error_kind=` (texto): ese es el `kind`;
- con `error=` de texto: ese es el `message`, y el `kind` es `error_kind` si
  viene y si no el nombre del evento;
- con `error_code=`: va a `error.code`.

Convenciones en origen, para que el tipo no se pierda:

- el texto de una excepción como argumento de log pasa a `error=exc`: 273
  llamadas (barrido por AST del 2026-12-07). 253 lo pasan tal cual
  (`str(exc)`, `repr(exc)` o un f-string), 231 de ellas con `error=` y el
  resto con `reason`, `detail`, `why` o `missing`; las otras 20 lo recortan o
  lo meten en otra expresión (`str(exc)[:200]`). Otras 21 leen un atributo de
  texto de la excepción (`exc.message`, `exc.reason`, `exc.__cause__`) y pasan
  igual a `error=exc`; las que leen un código (`exc.code`, `exc.status_code`)
  se quedan;
- `error=type(exc).__name__` (94 llamadas, que hoy evitan a propósito el
  mensaje) pasa a `error_kind=type(exc).__name__`, y sigue sin mensaje; las 24
  que ya lo pasan con otro nombre (`error_type`, `exc_type`…) pasan también a
  `error_kind`;
- en `calendar_sync.py`, `error_kind=<código>` y `error_type=<tipo>` pasan a
  `error_code=` y `error_kind=`.

`test_096_log_calls_pass_no_exception_text.py` (aislamiento, criterios 1.7 y
4.4) barre por AST las llamadas de log y falla si el valor de algún argumento
contiene, en cualquier punto de su expresión, `str(exc)`, `repr(exc)`, un
f-string con la excepción o la lectura de un atributo de texto suyo
(`message`, `args`, `reason`, `detail`, `text`, `body`, `response`,
`__cause__`, `__context__`). Es estática a propósito:
la prueba 8.3 solo ve los caminos que recorre, y esta, todos.

Mientras se ejecuta una herramienta, se validan sus argumentos o se llama a un
modelo (criterio 4.4), una variable de contexto, `no_text_zone`, hace que
`message` quede vacío y que `stack` se forme solo con los marcos
(`traceback.StackSummary.format()`) y los tipos de la cadena de excepciones,
sin ningún mensaje.

**La marca viaja con la excepción.** La variable de contexto solo alcanza a
los logs escritos dentro de la zona, pero la misma excepción la vuelven a
registrar más arriba `handler.llm_failed`, `schedule_turn.tool_failed`,
`turn.failed`, `consumer.turn_failed` y `jobs.handler_failed`. Por eso, al
salir de la zona, el gestor marca la excepción que la atraviesa. `error_fields`
trata como sin texto **toda la cadena** (`__cause__`, `__context__`) de una
excepción si cualquiera de sus eslabones lleva la marca. Si alguien envuelve el
error sin encadenarlo (`raise X(str(exc))`), la marca se pierde; la prueba 8.3
recorre esos eventos de fuera con el centinela, y un rojo señala el sitio.

El código de error del proveedor va en `error.code` cuando lo hay.

Anidado y no con claves con punto: CloudWatch lo filtra como `$.error.kind`, y
Datadog lee los atributos estándar anidados sin remapear.

**SQLAlchemy no oculta los parámetros.** Los tres `create_async_engine` de
`db/base.py` no fijan `hide_parameters`, así que un `INSERT` fallido de un
mensaje entrante mete su texto y el número del remitente en el mensaje de la
excepción (`[parameters: …]`), y con este procesador acabaría en
`error.message`. Los tres pasan a `hide_parameters=True`, y la prueba 8.3 añade
un fallo de base de datos con el centinela.

**Enmienda del 2026-12-08: `hide_parameters` no basta.** Comprobado contra el
Postgres local con el motor de la aplicación:

- una restricción única repite la fila en `DETAIL`;
- un `CAST` que falla en el servidor la cita en la primera línea;
- asyncpg la cita si no puede codificar el argumento (`DataError`, 22000).

La prueba de T018 no lo veía: su caso usaba un valor demasiado largo, que no se
repite. La cadena resume ahora esos errores (contrato `log-record.md` §2,
«Errores de Postgres»), y T018 lleva un quinto caso con el driver de verdad.

## R6. La versión

**Hoy.** Los dos despliegues ya pasan `--build-arg NEXUS_GIT_SHA="$SHA"` a las
dos imágenes (`deploy-staging.yml:98`, `deploy-prod.yml:135`), pero solo el
`Dockerfile` de la API lo declara (`apps/api/Dockerfile:90-91`). El del worker
lo pierde.

**Decisión.** `ARG`/`ENV NEXUS_GIT_SHA=unknown` en la etapa final del
`Dockerfile` del worker, y el procesador `add_version` escribe `version` desde
esa variable en todo log, con `unknown` si falta.

## R7. pgbouncer

**Hoy.** La tarea (`20-services/pgbouncer.tf:90`) no fija nada de logs. La
imagen `edoburu/pgbouncer` v1.24.1-p1 solo escribe una opción si su variable
viene con valor, y los valores por defecto de pgbouncer son
`log_connections = 1`, `log_disconnections = 1`, `log_stats = 1` y
`stats_period = 60`.

**Decisión.** `LOG_CONNECTIONS=0`, `LOG_DISCONNECTIONS=0` y `LOG_STATS=0` en la
tarea. `log_pooler_errors` se queda en 1: es lo que registra los fallos de
autenticación y de conexión (criterio 6.3).

## R8. Lo que leen hoy las alarmas

Comprobado con `aws logs describe-metric-filters` el 2026-12-07: en los grupos
`/nexus/staging/*` y `/nexus/prod/*` hay exactamente estos filtros, todos en
Terraform:

| Entorno | Grupo | Patrón |
|---|---|---|
| staging y prod | `scheduler` | `{ $.event = "ops.meta_reconciliation" }` |
| staging y prod | `scheduler` | `{ $.event = "platform_alert" }` |
| prod | `scheduler` | `{ $.event = "leader.term_failed" }` |
| prod | `api`, `runner`, `scheduler`, `egress`, `metering` | `"password authentication failed"` |

Ningún evento que sustituye esta spec aparece en ellos. El texto
`password authentication failed` sale del mensaje de la excepción de asyncpg:
con R5 queda en `error.message` (fuera de las zonas sin texto) y el patrón de
texto lo sigue encontrando en la línea. Un test lo fija (Requisito 9).

## R9. Cómo se prueban los logs sin engañarse

`structlog.testing.capture_logs()` **sustituye la cadena de procesadores**: un
test que lo use para comprobar que no hay teléfonos pasaría aunque el seudónimo
no existiera. Los tests de esta spec configuran la cadena real de R1 con un
renderizador JSON que escribe en un búfer, y añaden un manejador en el logger
raíz para las líneas de `logging` estándar. Luego leen **la salida
renderizada**, que es lo que llegaría a CloudWatch.

Los tests de aislamiento existentes que reconfiguran structlog
(`test_6_logs_carry_tenant_id.py` restaura la configuración guardada) se dejan
como están.

## R10. Nombres reservados

El procesador escribe `version`, `error` y, en `http.request`, `http`; las
líneas de `logging` estándar llevan `logger`. Barrido de las llamadas de log
del código de producto:

- `version=`: 5 llamadas. Si no cambian de nombre, `add_version` las pisa:
  - `main.py:89` (`api.startup`, la versión del paquete) → `app_version`;
  - `services/partner_provisioning.py:152` y `api/admin/agent_configs.py:1123,
    1137` (la versión de una configuración de agente) → `config_version`;
  - `streams/whatsapp_health_cron.py:149` (la versión de la Graph API de Meta)
    → `graph_version`.
- `error=`: 364 llamadas, ver R5.
- `http=` y `logger=`: ninguna.

Una prueba del contrato falla si alguna llamada de log pasa `version`, `http` o
`logger` como argumento.

## R11. Un catálogo propio para los eventos de cierre

El catálogo de la garantía 6 (`specs/047-…/contracts/events.md` §5) y su
barrido (`test_49_new_events_carry_tenant_and_agent.py`) exigen `tenant_id`
explícito en **toda** emisión de un evento catalogado. Dos de los eventos de
esta spec no siempre tienen negocio: `cron.run_complete` en los crons que
barren todos los negocios en una pasada, e `inbound.outcome` cuando el negocio
no se resuelve. Meterlos en ese catálogo pondría `test_49` en rojo o obligaría a
relajarlo.

**Decisión.** Los cinco eventos se declaran en `contracts/events.md` de esta
spec, que dice para cada uno si el `tenant_id` es obligatorio o «cuando lo
haya». Los barre una prueba nueva con las mismas reglas que `test_49` (nombre
literal, sin `**kwargs`, solo campos declarados, ninguno de texto ni `result`).
El escáner de `test_49` se saca a un módulo de ayuda compartido,
`tests/isolation/_event_sweep.py`, **sin cambiar ninguna de sus aserciones**,
para que las dos pruebas usen el mismo y no diverjan. El criterio 7.7 de la
spec se corrige para decir esto.

## R12. Lo que más carga `Settings`

- La imagen `renderer` no carga la configuración de `nexus_api` (solo la cita en
  un comentario).
- `qa-langgraph-server` sí (`auth.py:31`), pero no se despliega en ningún
  entorno: en local usa la clave de desarrollo.
- `tests/unit/test_config.py::_set_prod_secrets` es, por su propio comentario,
  «la especificación de lo que un despliegue necesita»: entra ahí
  `NEXUS_LOG_PSEUDONYM_KEY`. Pero no todas las pruebas que arrancan `Settings()`
  fuera de `dev` pasan por ella: las de staging de `test_email_delivery_mode.py`
  ponen `NEXUS_ENVIRONMENT=staging` y construyen `Settings()` sin llamarla.
  Todas esas reciben la clave (tarea T021).
- El `data` de Terraform falla el `plan` de un workspace donde el secreto no
  exista: Luis crea los dos secretos (staging y prod) a la vez, como hizo con
  las claves de Datadog, aunque prod no se use hasta pasar a `main`.

## R13. Dónde está hoy el identificador del cliente

Barrido con `ast` de las 1.153 llamadas de log (resultado completo en
`data-model.md` §1 y §2). Lo que decide el diseño:

- **Ninguna llamada pasa `user_id`, `wa_id`, `psid` ni `igsid`.** El
  identificador llega por `thread_id` (2 de sus 7 usos), `recipient` (en claro,
  al bloquear por baja), `to` (en claro, en la prueba de envío del panel),
  `wamid` y `provider_message_id` (en base64), y por texto libre.
- **Ya hay tres enmascaradores distintos** en logs (`owner_channel_flow._mask_phone`,
  `direct_messages.mask_phone`, que deja 8 de 11 dígitos a la vista, y
  `guardrails/pii.mask_phone`, que nadie usa). Sus llamadas pasan a dar el valor
  crudo con un nombre de la lista y el procesador decide: un flujo por concepto.
- **El número del negocio tiene la misma forma que el del cliente.** Por eso la
  exención es por nombre de campo, no por forma.
- **273 llamadas pasan el texto de una excepción** (231 como `error=str(exc)`,
  22 con otro nombre como `reason`, `detail`, `why` o `missing`, y 20 recortado
  o dentro de otra expresión), y 21 leen un atributo de texto de ella (R5). El texto de error de un
  proveedor de MCP (Amigable, WooCommerce) puede llevar nombres: dentro de una
  herramienta lo tapa la zona sin texto; fuera, solo la red de dígitos (riesgo
  escrito en `data-model.md` §5).
- **Cuatro módulos usan `logging` estándar con `extra={…}`** (`connectors/catalog.py`,
  `connectors/runtime.py`, `media_storage/storage.py`,
  `multimodal/processor.py`): el `ProcessorFormatter` de R1 los recoge con
  `ExtraAdder`.

## R14. Dónde se fija el negocio en el worker

El worker no fija nada hoy (ni lo hace código de la API que el worker
ejecute). Lo que decide el diseño:

- `asyncio.create_task` y `gather` copian el contexto al crear la tarea: lo que
  se fija en un hijo no vuelve al padre, pero lo que fija un padre lo heredan
  todos sus hijos.
- **Hay tareas que procesan varios negocios seguidos en el mismo contexto**:
  los 64 `_slot_worker` del consumidor de entrada (el turno corre en línea con
  ventana 0), el reclamador, `owner_fanout`, los tres consumidores de
  coexistencia, el de facturación, el de medición, `grade_consumer`,
  `owner_outbox`, el bucle principal del despachador de salida y casi todos los
  crons por negocio. Un `bind_contextvars` suelto ahí deja el negocio A en las
  líneas del negocio B.

**Decisión.** Un solo ayudante, `tenant_log_scope(tenant_id, channel_id=None)`,
en `nexus_api/core/logging_context.py` junto a `bind_tenant`,
envoltorio de `structlog.contextvars.bound_contextvars` (restaura lo anterior al
salir, también con una excepción). Nunca `bind_contextvars` en el worker. Se
pone en:

| Sitio | Qué fija |
|---|---|
| `consumer.handle_entry` (`streams/consumer.py:618-697`) | negocio y canal de la entrada |
| `consumer.execute_due_turn` (`:212`) y `dispatcher.run_turn` | negocio; el canal, justo después de `_load_turn` (`dispatcher.py:1193`) |
| `outbound._drain_tenant` | negocio; el canal, por mensaje en `_send_one` tras `:695` |
| `jobs.consumer.process_entry` (`jobs/consumer.py:229`) | negocio (ya construye `bound` a mano: se sustituye) |
| `owner_fanout`, coexistencia, `grade_consumer`, `owner_outbox`, medición | negocio (y canal si lo hay) por entrada |
| `push.dispatcher.drain_tenant` y `conversions.dispatcher.drain_tenant` | negocio, por tanda. **Añadidos al implementar** (2026-12-08): no estaban en esta tabla y el barrido de T028 los encontró en `bootstrap.py` (`push-dispatcher`, `conversion-events-dispatcher`) |
| cada iteración por negocio de los crons | negocio, con el ayudante `each_tenant` de `run_periodic` |

El latido del turno (`turns.keep_alive`, creado en `dispatcher.py:1142`) se
crea antes de conocer el canal: hereda el negocio, no el canal. Es correcto.

Dos de la lista de arriba no fijan negocio, a sabiendas:

- **El reclamador** (`streams/claimer.py`) devuelve las entradas a
  `handle_entry`, que ya lo fija; sus propios logs son del stream entero.
- **El consumidor de facturación** (`billing/process_event.py`) trabaja por
  partner (créditos y cargos de Stripe) y ya lleva `partner_id` explícito en
  cada línea. No hay negocio que fijar.

Tampoco fijan negocio, y no estaban en la lista (los encontró el barrido de
T028):

- **`heartbeat`**: el latido del proceso, no trabaja para ningún negocio.
- **`scheduler-leader`**: el candado del planificador; arranca las periódicas,
  que fijan el suyo con `each_tenant` (Fase 7).
- **`promote-subscriber`**: invalida la caché de agentes. No abre la base ni
  corre trabajo del negocio, y su línea ya lleva el negocio del mensaje.

**Cómo se puso** (2026-12-08). Donde el negocio o el canal se conocen a mitad
de una función, la función se parte en dos y la segunda corre dentro del
ámbito (`_handle_event`, `_execute_due_turn`, `_run_loaded`,
`_drain_tenant_rows`, `_send_resolved`, `_process_job`, `_grade_one`,
`_persist_tenant`…), en vez de reindentar el cuerpo entero. La coexistencia
lo fija una vez, en el `drain_once` que comparten sus tres consumidores.

**El canal.** La tabla dice «y canal si lo hay» para el reingreso del dueño,
la coexistencia, `grade_consumer`, `owner_outbox` y la medición: ninguno lo
fija, porque ninguno trae en la entrada un canal del negocio. Las entradas de
`grade_consumer`, de la medición y del reingreso no lo llevan; la coexistencia
lleva el `phone_number_id` y busca el canal dentro de cada manejador; y
`owner_outbox` escribe al dueño por el canal de Auphere
(`resolve_channel_for_owner`), que no es del negocio: ponerlo en `channel_id`
confundiría.

**Residuo conocido.** LiteLLM crea su bucle de registro
(`litellm_core_utils/logging_worker.py`) de forma perezosa, en la primera
llamada, y ese bucle hereda el negocio de quien la hizo. Cada tarea que
encola sí corre en el contexto de quien la encoló (`copy_context`), así que
solo las líneas propias del bucle, que son errores raros, saldrían con el
negocio de la primera llamada del proceso.

La prueba del criterio 2.3 no enumera sitios: recorre las tareas que arranca
`bootstrap.py` y, para cada consumidor con entradas de un negocio, comprueba
que sus líneas llevan ese `tenant_id`. Las que trabajan por partner o por stream
entero se excluyen por su nombre y con esta razón.

## R15. Un bucle común para las tareas periódicas

No existe: cada una de las más de 40 tareas periódicas del `scheduler` tiene su
propio `while not stop.is_set()`, con dos ayudantes parciales
(`wallet_crons._loop`, 5 crons; `reservations_cron.run_for_reservation_tenants`,
4). `bootstrap._spawn` solo hace `create_task(coro, name=name)` y no ve las
pasadas. Las tareas del `scheduler` las crea `run_exclusive` y nadie las espera:
un cron cuyo bucle revienta muere en silencio.

**Decisión.** `nexus_api/core/periodic.py` (lo usan también los bucles
periódicos que viven en la API, como el drenador de `core/metrics.py:173`) con
`run_periodic(name, every, stop, pass_fn)`:

- mide cada pasada y escribe `cron.run_complete` (con la agrupación del
  criterio 7.5 cuando `every < 300`);
- captura cualquier excepción de una pasada (`outcome = failed`, objeto
  `error`) y sigue; nunca deja morir el bucle;
- escribe `<name>.start` y `<name>.stopped` como hoy;
- ofrece `each_tenant(tenant_ids)`, que itera con `tenant_log_scope` y una
  excepción por negocio que no tumba la pasada (`<name>.tenant_failed`, como hoy
  en `pass_over_tenants`).

`pass_fn` devuelve un diccionario de recuentos o nada. Las tareas migran todas:
los dos ayudantes parciales pasan a llamarlo, y el nombre que recibe es el de
su tarea en `bootstrap.py` (el mismo de `SCHEDULER_TASK_NAMES`), así que una
prueba puede comprobar que **toda** tarea periódica de ese conjunto escribe
`cron.run_complete` con su nombre.

**Volumen** (criterio 7.5 y CE-006): con la agrupación cada 300 s, doce tareas
rápidas dan unas 104.000 líneas al mes, cuatro de 300 s unas 35.000, y el resto
(10 min a 24 h) unas 26.000: unas 165.000 en total, frente a las más de 3,5
millones que daría un evento por pasada.

**Descartado.** Envolver `_spawn` (no ve las pasadas); dejar los bucles y
añadir el evento en cada uno (más de 40 sitios que divergen otra vez).

### Inventario (T002, 2026-12-07)

Leído en el código de la rama `096-logs-limpios`. Rutas: `wk/` es
`apps/worker/src/nexus_worker/`, `api/` es `apps/api/src/nexus_api/`, y
`bootstrap` es `wk/bootstrap.py`. Las líneas son las de hoy.

En cada fila, «fichero» da la línea del `def run_*` y la del `while`. Tras el
`·` va la línea del `_spawn` en `bootstrap`, con lo que le pasa. En «Negocios»,
la línea es la del `for` que recorre negocios, filas o partners; la del `def`
solo cuando se nombra la función que da la lista (`_list_tenants_with_open`,
`_list_tenants_with_orphans`, `_list_active_tenants`). Una «p» delante de los
eventos es el **prefijo de log de hoy**. Los eventos de detalle se citan con la
línea del literal. Otras sesiones editan este worktree a la vez: las líneas
valen a 2026-12-07, y las renombradas por T010 (`main.py:89`,
`whatsapp_health_cron.py:151`) no mueven ninguna de las citadas.

**Cuadre.** Hay 46 nombres en `SCHEDULER_TASK_NAMES` (`bootstrap:177-256`).

- **2 no son periódicas:** `heartbeat` y `grade-consumer`.
- **44 son periódicas.** Por intervalo:
  - **12 por debajo de 300 s:** `operator-alerter`, `platform-watcher`, `reminder`, `schedule-dispatch`, `isolation-event-drainer`, `isolation-watcher`, `owner-consultation-timeout-sweep`, `workflow-pack` y las cuatro de Reservas rápidas (`reservations`, `offers`, `outbox`, `calendar`).
  - **4 de 300 s:** `partner-charges`, `service-memberships`, `owner-fanout-sweep` e `inbox-autoclose`.
  - **28 de 600 s a 24 h.**

  Cuadra con el «doce / cuatro / resto» de R15. La cuenta al día de las 28 es:

  | Intervalo | Tareas | Pasadas al día |
  |---|---|---|
  | 1 h | 11 | 24 × 11 = 264 |
  | 6 h | 5 | 4 × 5 = 20 |
  | 24 h | 7 | 7 |
  | 10 min | 2 | 144 × 2 = 288 |
  | 15 min | 3 | 96 × 3 = 288 |

  Suman 867 al día, 26.010 al mes, que son los 26.000 de R15. No cuenta lo que
  añade el drenador de la API (ver «No encajan», 3).
- **Primera pasada e intervalo.** Las 44 hacen la primera pasada al arrancar.
  **Ninguna espera antes de la primera pasada.** El intervalo:
  - **43** esperan un intervalo fijo después de cada pasada, con
    `wait_for(stop.wait(), timeout=…)`. Es un retardo fijo, no una frecuencia
    fija: una pasada larga retrasa la siguiente. Ninguna calcula el intervalo
    en cada vuelta.
  - **`isolation-event-drainer` va aparte:** no espera mientras hay cola, y
    espera 1 s cuando está vacía (ver «No encajan», 3).
- **Cómo paran.** Todas salen del bucle cuando ve `stop` puesto.
  - Bajo el candado, `run_exclusive` además las **cancela**: con
    `_cancel_all` (`api/core/leader.py:46-50`, llamado en `:95`) al parar y
    cuando falla el ping de `:93`. Con la cancelación, hoy no se escribe
    `<p>.stopped` (está después del bucle, no en un `finally`).
  - `heartbeat` admite `stop=None` (`health.py:58`) y borra su clave al
    salir.
  - En la API, el drenador tiene su propio evento (`drainer_stop`,
    `api/main.py:49`): se pone, se espera 3 s y luego se cancela (`:97-101`).
- **De dónde sale el intervalo.** Es una constante del módulo, salvo en cinco
  que lo reciben de `WorkerSettings` desde `bootstrap`: `cost-rollup`,
  `isolation-watcher`, `continuous-eval`, `memory-versions-retention` y
  `data-retention`.
- **Liderazgo.** Todas corren bajo el único candado de `run_exclusive`
  (`bootstrap:749-762`, `api/core/leader.py:53`). Ninguna tiene liderazgo
  propio. `heartbeat` se arranca fuera del candado (`bootstrap:725`;
  `scheduler_tasks(heartbeat=False)` en `:760`).

| # | Nombre | Fichero:línea | Periódica | Intervalo | 1.ª pasada | Negocios | Eventos de hoy | La pasada devuelve → `counts` | Encaja |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `heartbeat` | `wk/health.py:54` (while `:64`) · `bootstrap:471-476`, arrancado en `:725` | no: latido de vida, uno por proceso | 20 s fijo (`HEARTBEAT_INTERVAL_S`, `health.py:29`; TTL 60 s) | al arrancar | ninguno | `heartbeat.start` `:63`, `.payload_failed` `:72`, `.write_failed` `:76`, `.stopped` `:87` | — | **no**: se queda |
| 2 | `operator-alerter` | `wk/streams/operator_alerts.py:104` (while `:113`) · `bootstrap:591-594` | sí | 30 s (`:70`) | al arrancar | bucle propio `_process_pending` `:136`, ACTIVE, `tenant_scoped_session`, **sin try por negocio** | p `operator_alerter`: start `:111` (`tick_seconds`, `providers`); sin cierre; fallo `.tick_failed` `:119`; stopped `:122`; detalle `.batch` `:165`, `.duplicate_skipped` `:195`, `.no_recipient` `:222`, `.no_channel` `:231`, `.unsupported_provider` `:248`, `.send_failed` `:280`, `.sent` `:297`, `.whatsapp_unavailable` `:392`, `.channel_recipient_failed` `:451`, `.channel_recipients_sent` `:468` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 3 | `grade-consumer` | `wk/streams/grade_consumer.py:211` (while `:227`) · `bootstrap:599-607` | no: consumidor del stream `nexus:grade` | espera 10 s solo con el stream vacío (`idle_seconds`), 1 s tras un error | al arrancar (lee primero) | por entrada (`tenant_id` del payload) | `grade.consumer.disabled_no_grader` `:223` (vuelve sin bucle), `.start` `:226`, `.tick_failed` `:236`, `.stopped` `:239`; detalle `grade.deferred_batch` `:207`, `grade.unparseable_entry` `:166`, `grade.deferred_failed` `:200` | — | **no**: se queda |
| 4 | `platform-watcher` | `wk/streams/platform_watcher.py:403` (while `:410`) · `bootstrap:608` | sí | 60 s (`:54`) | al arrancar | ninguno (escanea Redis; una alerta puede llevar `tenant_id`) | p `platform_watcher`: start `:409`; fallo `.tick_failed` `:416`; stopped `:419`; detalle **`platform_alert` `:365-366` (alarma)**, `.dedup_failed` `:387`, `.mark_failed` `:399` | `list[Alert]` → `alerts` | sí |
| 5 | `reminder-cron` | `wk/streams/reminder_cron.py:53` (while `:61`) · `bootstrap:609` | sí | 30 s (`:50`) | al arrancar | bucle propio `_process_pending` `:80`, ACTIVE, sin try | p `reminder_cron`: start `:59`; fallo `.tick_failed` `:67`; stopped `:70`; detalle `.batch` `:104`, `.dispatch_failed` `:150`, `.dispatched` `:160` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 6 | `schedule-dispatch-cron` | `wk/streams/schedule_dispatch_cron.py:179` (while `:186`) · `bootstrap:611` | sí | 30 s (`:48`) | al arrancar | por fila vencida: `_due` `:163` da `(tenant_id, schedule_id, slot)`, try por fila | p `schedule_dispatch_cron`: start `:185`; cierre `.fired` `:190` (solo si >0); fallo `.tick_failed` `:194` (warning); **sin `.stopped`**; detalle `schedule_dispatch.too_late` `:91`, `.notice_failed` `:139`, `.failed` `:171` | `int` → `fired` | sí; `tenant_log_scope` por fila, no `each_tenant` |
| 7 | `cobranza-reminder-cron` | `wk/streams/cobranza_reminder_cron.py:171` (while `:184`) · `bootstrap:617-620` (`redis`) | sí | 3600 s (`:109`); actúa solo a la hora local del negocio, una vez al día | al arrancar | bucle propio `_cron_pass` `:235`, ACTIVE; try solo alrededor del envío (`:246`); la lectura de la política (`:236`) queda fuera | p `cobranza_reminder_cron`: start `:183`; fallo `.tick_failed` `:190`; stopped `:193`; por negocio `.tenant_failed` `:256` y **`.swept` `:262`** (detalle por negocio con `tenant_id`, no cierre); `.day_marker_unavailable` `:283`, `.templates_unavailable` `:433`; detalle `cobranza_reminder.unknown_timezone` `:154`, `.channel_unresolved` `:352`, `.channel_resolved` `:365`, `.run_cap_reached` `:387`, `.queued` `:413`, `.page_cap_reached` `:462`, `.skipped_opt_out` `:604` | `None` → `tenants`, `tenant_failed`, `swept` | sí; renombre (R) |
| 8 | `agent-sales-poll-cron` | `wk/streams/agent_sales_poll_cron.py:56` (while `:62`) · `bootstrap:639` | sí | 21600 s (`:41`) | al arrancar | bucle propio `_poll_all_tenants` `:80`, ACTIVE, try por negocio | p `agent_sales_poll_cron`: start `:60`; fallo `.tick_failed` `:68`; stopped `:71`; por negocio `.tenant_failed` `:85` (warning); detalle `.recorded` `:132` | `None` → `tenants`, `tenant_failed` | sí |
| 9 | `partner-receipt-cron` | `wk/streams/partner_receipt_cron.py:53` (while `:59`) · `bootstrap:640` | sí | 3600 s (`:40`); solo actúa el día `EMISSION_DAY` (`:43`, hora de Madrid) | al arrancar | partners (`_maybe_emit` `:90`, try por partner) | p `partner_receipt_cron`: start `:57` (`emission_day`); fallo `.tick_failed` `:65`; stopped `:68`; detalle `.emitting` `:89`, `.partner_failed` `:94`, `.no_billing_email` `:114` | `None` → `partners` (0 fuera del día) | sí (P) |
| 10 | `partner-charges-cron` | `wk/streams/partner_charges_cron.py:54` (while `:59`) · `bootstrap:642` | sí | 300 s (`:31`) | al arrancar | partners, dentro de `api/services/partner_billing` | p `partner_charges_cron`: start `:58`; fallo `.tick_failed` `:65`; stopped `:68`; detalle `partner_charges.refreshed` `:42`, `.recharges` `:45`, `.postpaid` `:51` | `None` (`tick` `:35`); que devuelva `refreshed`, `recharges`, `postpaid` | sí (P) |
| 11 | `service-memberships-cron` | `wk/streams/service_memberships_cron.py:28` (while `:33`) · `bootstrap:643` | sí | 300 s (`:25`) | al arrancar | dentro de `api/services/service_memberships.py:796` (`tick`; bucle `:812`, ACTIVE, try por negocio) | p `service_memberships_cron`: start `:32`; cierre `.tick` `:37` (solo si cobró o releyó); fallo `.tick_failed` `:41`; stopped `:44`; por negocio **`membership.tick_failed` (`api/services/service_memberships.py:827`)** | `dict` `charged`, `reread` | sí; el bucle por negocio pasa a `each_tenant` (R) |
| 12 | `wallet-renewal-cron` | `wk/streams/wallet_renewal_cron.py:144` (while `:150`) · `bootstrap:644` | sí | 3600 s (`:45`) | al arrancar | partners (`:83`, try → `.renew_failed` `:102`) y sus negocios (`:106`, try → `.seed_failed` `:128`), con `apply_partner_to_session` | p `wallet_renewal_cron`: start `:148`; cierre `.swept` `:136` (solo si algo); fallo `.tick_failed` `:156`; stopped `:159` | `dict` `renewed`, `replenished`, `seeded` | sí (P) |
| 13 | `expire-credit-cron` | `wk/billing/expire_credit_cron.py:118` (while `:127`) · `bootstrap:645` | sí | 86400 s (`:105`) | al arrancar | ninguno (consulta global a `partner_wallets`) | p `expire_credit_cron`: start `:125`; cierre `.swept` `:114` (solo si >0); fallo `.tick_failed` `:136`; stopped `:139`; detalle `metering.credit_expired` `:97` | `int` → `expired` | sí |
| 14 | `expire-signups-cron` | `wk/signup/expire_signups_cron.py:48` (while `:57`) · `bootstrap:646` | sí | 86400 s (`:30`) | al arrancar | ninguno | p `expire_signups_cron`: start `:55`; cierre `.swept` `:44` (solo si >0); fallo `.tick_failed` `:67`; stopped `:70` | `int` → `expired` | sí |
| 15 | `isolation-event-drainer` | `api/core/metrics.py:173` (while `:193`) · `bootstrap:647`; **también en la API**, `api/main.py:50-51` (para en `:97-101`) | sí, como drenador de una cola en memoria (ver 3) | 1 s solo con la cola vacía (`poll_seconds`, `:177`); sin espera mientras haya lotes de 100 | al arrancar | por evento (`tenant_scoped_session` `:205`, try → `isolation_events.persist_failed` `:215`) | p `isolation_event_drainer`: start `:192`; stopped `:220`; sin cierre ni fallo de pasada (`isolation_events.queue_full` `:151` lo escribe quien encola) | nada → `persisted`, `failed` | con condición (3) |
| 16 | `cost-rollup-cron` | `wk/streams/cost_rollup_cron.py:54` (while `:62`) · `bootstrap:648-651` | sí | `ws.cost_rollup_tick_seconds` (`wk/config.py:105`, 3600 s) | al arrancar | bucle propio `_process` `:84`, ACTIVE, sin try | p `cost_rollup_cron`: start `:60`; fallo `.tick_failed` `:68`; stopped `:71`; detalle `.threshold_exceeded` `:151` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 17 | `isolation-watcher` | `wk/streams/isolation_watcher.py:44` (while `:52`) · `bootstrap:652-655` | sí | `ws.isolation_watcher_tick_seconds` (`config.py:106`, 60 s) | al arrancar | bucle propio `_process` `:71`, ACTIVE, sin try | p `isolation_watcher`: start `:50`; fallo `.tick_failed` `:58`; stopped `:61`; detalle `.audit_emitted` `:126` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 18 | `whatsapp-health-cron` | `wk/streams/whatsapp_health_cron.py:56` (while `:65`) · `bootstrap:656` | sí | 3600 s (`:52`) | al arrancar | bucle propio `:69` (`_list_active_tenants` `:158`, ACTIVE), mira `stop` entre negocios, sin try | p **`whatsapp_health`**: start `:62`; fallo `.tick_failed` `:76`; stopped `:79`; detalle `meta.graph_version_expiring` `:149-150` (una vez al día, **fuera del try** en `:66`, estado `warned_on` entre pasadas), `.fetch_failed` `:224`, `.quality_changed` `:259` | `None` → `tenants`, `tenant_failed` | sí; cambia (C); ver 6 |
| 19 | `tiktok-token-refresh-cron` | `wk/streams/tiktok_token_refresh_cron.py:63` (while `:79`) · `bootstrap:657` | sí, con `tiktok_enabled`; si no, vuelve sin bucle (`:70-75`) | 3600 s (`:59`) | al arrancar | bucle propio `:82`, ACTIVE, mira `stop`, sin try | p **`tiktok_token_refresh`**: `.disabled` `:74`; start `:77`; fallo `.tick_failed` `:89`; stopped `:92`; detalle `.rotated` `:205`, `.failed` `:245` | `None` → `tenants`, `tenant_failed` | sí; cambia (C); guarda fuera (4) |
| 20 | `meta-social-cron` | `wk/streams/meta_social_cron.py:50` (while `:65`) · `bootstrap:658` (`redis`) | sí | 21600 s (`:40`) | al arrancar | bucle propio `:71`, **todos** los negocios (también archivados), mira `stop`; sin try por negocio (sí por canal, `:119`) | p `meta_social_cron`: start `:63`; fallo `.tick_failed` `:78`; stopped `:83`; detalle `.purged` `:115`, `.check_failed` `:121`, `.resubscribed` `:144`, `.disconnected_access_lost` `:157` | `None` → `tenants`, `tenant_failed` | sí; cambia (C); recurso (5) |
| 21 | `continuous-eval-cron` | `wk/streams/continuous_eval_cron.py:54` (while `:67`) · `bootstrap:659-666` | sí, pero apagada por defecto: con `enabled=False` gira sin hacer nada | `ws.continuous_eval_tick_seconds` (`config.py:113`, 21600 s); `enabled` = `ws.continuous_eval_enabled` (`config.py:112`, `False`) | al arrancar | bucle propio `_process` `:87`, ACTIVE, try por negocio | p `continuous_eval_cron`: start `:65` (`enabled`); fallo `.tick_failed` `:74`; stopped `:77`; por negocio `.tenant_failed` `:92`; detalle `.run_aborted` `:168` y **`.run_complete` `:176`** (se queda, contrato §4) | `None` → `tenants`, `tenant_failed` | sí; guarda fuera (4) |
| 22 | `memory-versions-retention-cron` | `wk/streams/memory_versions_retention.py:79` (while `:94`) · `bootstrap:667-672` | sí | `ws.memory_retention_tick_seconds` (`config.py:119`, 86400 s) | al arrancar | ninguno (DELETE global con el rol dueño) | p **`memory_versions_retention`**: start `:89-90` (`retention_days`); cierre `.swept` `:97-98` (siempre); fallo **`.error` `:108`** (`log.exception`); **sin `.stopped`** | `int` → `deleted` | sí |
| 23 | `owner-consultation-timeout-sweep` | `wk/streams/owner_consultation_timeout_cron.py:47` (while `:55`) · `bootstrap:673-676` | sí | 60 s (`:34`) | al arrancar | negocios con consultas abiertas (`_list_tenants_with_open` `:73`), bucle `_tick` `:69`, sin try | p **`owner_consultation_sweep`**: start `:53`; fallo `.tick_failed` `:61`; stopped `:64`; detalle `.reminded` `:115`, `.timed_out` `:127` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 24 | `owner-fanout-sweep` | `wk/streams/owner_fanout_sweep.py:61` (while `:78`) · `bootstrap:677` (`redis`) | sí | 300 s (`:55`) | al arrancar | negocios con huérfanos (`_list_tenants_with_orphans` `:127`), bucle `_tick` `:109`, sin try | p `owner_fanout_sweep`: start `:71-72`; cierre `.tick_done` `:120-121` (solo si reencoló); fallo `.tick_failed` `:90`; stopped `:93`; detalle `.reenqueued` `:188-189` | `None` → `reenqueued`, `tenants`, `tenant_failed` | sí; cambia (C) |
| 25 | `connector-reconcile-cron` | `wk/streams/connector_reconcile_cron.py:64` (while `:72`) · `bootstrap:678` | sí | 600 s (`:43`) | al arrancar | bucle propio `:75` (ACTIVE, PAUSED, PROVISIONING), mira `stop`; sin try por negocio (sí por conector, `:111`) | p **`connector_reconcile`**: start `:70`; fallo `.tick_failed` `:82`; stopped `:85`; detalle `.failed` `:121` (por conector), `.applied` `:129` | `None` → `tenants`, `tenant_failed` | sí; cambia (C) |
| 26 | `partition-maintenance-cron` | `wk/streams/partition_maintenance_cron.py:55` (while `:61`) · `bootstrap:680` | sí | 21600 s (`:28`) | al arrancar | ninguno | p **`partition_maintenance`**: start `:60` (`tables`); cierre `.ok` `:64` (siempre, con la lista de nombres); fallo **`.failed` `:68`**; stopped `:71` | `list[str]` → `partitions` (cuántas) | sí |
| 27 | `checkpoint-retention-cron` | `wk/streams/checkpoint_retention_cron.py:140` (while `:153`) · `bootstrap:681` | sí | 86400 s (`:31`) | al arrancar | ninguno (GUC de mantenimiento) | p **`checkpoint_retention`**: start `:148-149` (`keep`, `max_age_days`); cierre `.ok` `:158` (siempre); fallo **`.failed` `:162`**; stopped `:165` | `dict` `trimmed_checkpoints`, `purged_threads` | sí |
| 28 | `data-retention-cron` | `wk/streams/data_retention_cron.py:268` (while `:282`) · `bootstrap:688-697` | sí | `ws.retention_tick_seconds` (`config.py:138`, 86400 s); ventanas `retention_media_days`, `retention_message_months` y `retention_usage_months` | al arrancar | solo el paso `delete_expired_runs` (`:231`, todos los negocios, sin try) | p **`data_retention`**: start `:276-277`; cierre `.ok` `:289` (siempre); fallo **`.failed` `:293`**; stopped `:296`; detalle `.cutoff_in_the_future` `:166-167`, `.partition_dropped` `:194`, `.schedule_runs_deleted` `:244` | `dict` con dos listas → `media_rows_anonymised`, `message_partitions_dropped` (cuántas), `schedule_runs_deleted`, `usage_partitions_dropped` (cuántas) | sí |
| 29 | `usage-alerts-cron` | `wk/streams/usage_alerts_cron.py:131` (while `:136`) · `bootstrap:683` | sí | 900 s (`:31`) | al arrancar | partners (dos listas, try por partner) | p `usage_alerts_cron`: start `:135`; cierre `.tick` `:140` (**debug**, siempre); fallo `.tick_failed` `:144`; stopped `:147`; detalle `.notified` `:58`, `.partner_failed` `:65`, `.wallet_notified` `:99`, `.wallet_failed` `:108`, `.client_balance_notified` `:119`, `.client_balance_failed` `:124` | `int`, `int` → `partners`, `wallets` | sí (P) |
| 30 | `workflow-pack-cron` | `wk/streams/workflow_pack_cron.py:16` (while `:22`) · `bootstrap:612` | sí | 30 s (`:13`) | al arrancar | partners, dentro de `api/packs/cron.py:60` (sin try) | p `workflow_pack_cron`: start `:21`; cierre `.tick` `:26` (solo si disparó); fallo `.tick_failed` `:30`; stopped `:33`; detalle `workflow_cron.disabled_expired` (`api/packs/cron.py:67`), `workflow_cron.fired` (`:94`) | `int` → `fired` | sí (P) |
| 31 | `teammate-task-expiry-cron` | `wk/streams/teammate_task_expiry_cron.py:39` (while `:45`) · `bootstrap:614` | sí | 600 s (`:28`) | al arrancar | ninguno (rol de la aplicación, tabla entera) | p `teammate_task_expiry_cron`: start `:44`; cierre `.tick` `:49` (solo si >0); fallo `.tick_failed` `:53`; stopped `:56` | `int` → `expired` | sí |
| 32 | `support-ticket-lifecycle` | `wk/streams/support_ticket_cron.py:28` (while `:35`) · `bootstrap:616` | sí | 900 s (`TICK_SECONDS`, `:25`) | al arrancar | ninguno en el cron | p **`support_ticket_cron`**: start `:34`; fallo `.tick_failed` `:41`; stopped `:44`; cierre **`support.lifecycle.pass` en `api/services/support_tickets/lifecycle.py:279`** (solo si algo); detalle `support.retention.delete_failed` `:201`, `support.uploads.delete_failed` `:246` (mismo fichero) | `dict` `reminded`, `resolved`, `closed`, `purged`, `uploads_expired` | sí; el `tick` inyectable (`:32`) se conserva |
| 33 | `reservations-cron` | `wk/streams/reservations_cron.py:189` → `run_for_reservation_tenants` `:132` (while `:143`) · `bootstrap:622` | sí | 60 s (`:51`) | al arrancar | `pass_over_tenants` (`def` `:105`, `for` `:116`): lista fresca en cada pasada (`Roster(ttl_seconds=0)`), try por negocio | p `reservations_cron`, f-strings del ayudante: start `:141`; fallo `.tick_failed` `:149`; stopped `:152`; por negocio `.tenant_failed` `:125`; detalle `.tenant` `:174` | `Tick` por negocio (`as_log()`: `asked`, `released`, `done`, `expired`, `offers`) | sí (T049) |
| 34 | `reservation-offers-cron` | `wk/streams/reservation_offers_cron.py:44` (ayudante) · `bootstrap:623` | sí | 15 s (`:29`) | al arrancar | `pass_over_tenants`, `Roster()` de 60 s (`reservations_cron.py:54`) | p `reservation_offers_cron` (ayudante); detalle `.advanced` `:40` | `int` (`noreply`) por negocio | sí (T049) |
| 35 | `reservation-outbox-cron` | `wk/streams/reservation_outbox_cron.py:295` (ayudante) · `bootstrap:624` | sí | 10 s (`:76`) | al arrancar | `pass_over_tenants`, `Roster()` de 60 s | p `reservation_outbox_cron` (ayudante); detalle `reservation_outbox.batch` `:291`, `.send_error` `:110`, `.skipped` `:194`, `.no_channel` `:231` | `int` (filas) por negocio | sí (T049) |
| 36 | `reservation-calendar-cron` | `wk/streams/reservation_calendar_cron.py:87` (ayudante) · `bootstrap:625` | sí | 120 s (`:43`); tope de 300 s por negocio (`:45`, `wait_for` `:76`) | al arrancar | `pass_over_tenants`, `Roster()` de 60 s | p `reservation_calendar_cron` (ayudante); detalle `.no_provider` `:70`, `.tenant` `:81` | `dict[str, int]` o `None` por negocio | sí (T049) |
| 37 | `reservation-templates-cron` | `wk/streams/reservation_templates_cron.py:107` (while `:111`) · `bootstrap:626` | sí | 900 s (`:38`) | al arrancar | bucle propio `cron_pass` `:80`, ACTIVE, try por negocio; un `MetaClient` por pasada, cerrado en el `finally` `:101-103` | p `reservation_templates_cron` (`NAME`, `:37`): start `:110`; cierre `.pass` `:115` (solo si pidió, falló o falló algún negocio); fallo `.tick_failed` `:119`; stopped `:122`; por negocio `.tenant_failed` `:91`; detalle `.tenant` `:100` | `Counter` → `requested`, `existing`, `failed`, `tenant_failed` y los motivos de `skipped` | sí |
| 38 | `inbox-autoclose-cron` | `wk/streams/inbox_autoclose_cron.py:94` (while `:99`) · `bootstrap:628` (`redis`) | sí | 300 s (`:43`) | al arrancar | bucle propio `cron_pass` `:65`, ACTIVE, try por negocio | p `inbox_autoclose_cron`: start `:97`; fallo `.tick_failed` `:105`; stopped `:108`; por negocio `.tenant_failed` `:74`; detalle `.tenant` `:82` | `int` → `closed` | sí |
| 39 | `ad-referral-retention-cron` | `wk/streams/ad_referral_retention_cron.py:64` (while `:70`) · `bootstrap:630` | sí | 86400 s (`:29`); `retention_ad_click_days` (`config.py:142`) se lee en cada vuelta **fuera del try** (`:71`) | al arrancar | bucle propio `:77`, **todos** los negocios, mira `stop`, sin try | p `ad_referral_retention_cron`: start `:69`; fallo `.tick_failed` `:88`; stopped `:91`; detalle `ad_referral_retention.cleared` `:83` | `None` → `tenants`, `tenant_failed`, `cleared` | sí; cambia (C) |
| 40 | `meta-reconciliation-cron` | `wk/streams/meta_reconciliation_cron.py:191` (while `:199`) · `bootstrap:631` | sí | 3600 s (`:48`); cuadra el día de ayer una sola vez | al arrancar | `reconcile_day` `:159`, **todos** los negocios, try por negocio | dos prefijos: p `meta_reconciliation_cron` (start `:198`, `.tick_failed` `:206`, stopped `:209`) y p `meta_reconciliation` (`.tenant_failed` `:165`; cierre **`.done` `:168-169`**, siempre, con `day`); **`ops.meta_reconciliation` `:181-182` (alarma)** | `ReconciliationReport` → `channels`, `channels_with_diff`, `missing` | sí |
| 41 | `model-lifecycle-cron` | `wk/streams/model_lifecycle_cron.py:58` (while `:65`) · `bootstrap:632` (`redis`) | sí | 3600 s (`:43`) | al arrancar | ninguno (catálogo) | p `model_lifecycle_cron`: start `:64`; fallo `.tick_failed` `:71`; stopped `:74`; cierre **`model_lifecycle.tick` en `api/services/model_lifecycle.py:878-879`** (siempre); detalle `model_lifecycle.retirement_blocked` (`:538`, mismo fichero) | `LifecycleReport` → `retirement_notices`, `moved_agents`, y cuántos `retired`, `prices_applied` y `blocked` | sí |
| 42 | `fx-rates-cron` | `wk/streams/wallet_crons.py:228` → `_loop` `:212` (while `:216`) · `bootstrap:633` | sí | 21600 s (`FX_TICK_SECONDS`, `:40`) | al arrancar | ninguno | p `fx_rates_cron`, f-strings de `_loop`: start `:215`; fallo `.tick_failed` `:222`; stopped `:225` | `int` → `rates` | sí (T049) |
| 43 | `bag-refill-cron` | `wallet_crons.py:232` → `_loop` · `bootstrap:634` | sí | 3600 s (`HOURLY`, `:41`); solo actúa el día 1 UTC | al arrancar | partners con bolsas (`_bag_partners`; bucle `:81`, sin try) | p `bag_refill_cron` (`_loop`) | `dict` partner → faltas → `partners`, `shortfalls` | sí (T049, P) |
| 44 | `bag-alerts-cron` | `wallet_crons.py:236` → `_loop` · `bootstrap:635` | sí | 3600 s | al arrancar | partners con bolsas (`:147`, sin try) | p `bag_alerts_cron` (`_loop`) | `int` → `sent` | sí (T049, P) |
| 45 | `ledger-reconciliation-cron` | `wallet_crons.py:240` → `_loop` · `bootstrap:636` | sí | 86400 s (`DAILY`, `:42`) | al arrancar | partners con bolsas (`:198`, sin try) | p `ledger_reconciliation_cron` (`_loop`); detalle `wallet.reconciliation_mismatch` `:203-204` | `list` → `mismatches` | sí (T049, P) |
| 46 | `attention-resolve-cron` | `wallet_crons.py:244` → `_loop` · `bootstrap:638` | sí | 3600 s | al arrancar | partners de la consola nueva (`_v2_partners`; bucle `:182`, try → `attention_resolve.partner_failed` `:186-187`) | p `attention_resolve_cron` (`_loop`) | `int` → `resolved` | sí (T049, P) |

En la columna «Encaja»:

- **(C)** La pasada recorre negocios y hoy **un negocio que falla corta la pasada
  entera**. Son once: `operator-alerter`, `reminder`, `cost-rollup`,
  `isolation-watcher`, `whatsapp-health`, `tiktok`, `meta-social`,
  `owner-consultation-timeout-sweep`, `owner-fanout-sweep`,
  `connector-reconcile` y `ad-referral-retention`. Se suma el paso
  `delete_expired_runs` de `data-retention`, y `cobranza` a medias. Con
  `each_tenant` el negocio siguiente sí corre: **es un cambio de
  comportamiento**, querido, y una prueba que esperase el corte lo verá.
- **(P)** Recorre **partners, no negocios**. Su bucle se queda dentro de
  `pass_fn` con sus propios `.partner_failed`: R14 deja fuera, con nombre y
  razón, lo que trabaja por partner.
- **(R)** Hay un evento por negocio con un sufijo que T042 barre. Ver «No
  encajan», 8.

#### No encajan, o encajan con condiciones

1. **`heartbeat` no pasa por `run_periodic`.** Es el latido de vida de cada
   proceso, no un cron:
   - corre fuera del candado (`bootstrap:725`) y en todas las familias;
   - escribe una clave en Redis cada 20 s;
   - un cierre cada 300 s por proceso sería ruido sin información.
2. **`grade-consumer` no pasa por `run_periodic`.** Es un consumidor de stream:
   solo espera con el stream vacío. Su `grade.consumer.tick_failed` (`:236`) se
   queda, y T042 tiene que excluirlo (ver 9).
3. **`isolation-event-drainer` entra con una condición.** No espera entre lotes
   mientras haya cola: con `every=1` a secas se quedaría en 100 eventos por
   segundo. **Decisión:** `pass_fn` vacía la cola, lote a lote, hasta que no
   queda nada, devuelve `persisted` y `failed`, y `every=1.0` es la espera con
   la cola vacía. Con `every < 300`, eso da un `ok` agrupado cada 300 s.

   Además arranca también en la **API** (`api/main.py:50-51`, servicio `api`):
   allí escribirá `cron.run_complete` con `cron="isolation-event-drainer"`.
   Son 288 líneas al día por réplica, fuera de las cuentas de R15. El contrato
   (`events.md` §4) dice «Servicio: `scheduler`»: queda por decidir si se
   admite `api` para este caso o si el drenador de la API se queda fuera. T002
   no lo resuelve.

   **Decidido (2026-12-09, T052):** se admite `api` para esta tarea, y el
   contrato §4 lo dice. El drenador es una sola función para los dos procesos;
   sacarlo de `run_periodic` solo en la API dejaría dos bucles para lo mismo.
4. **`tiktok-token-refresh-cron` y `continuous-eval-cron` apagadas: la guarda,
   antes de `run_periodic`.** `tiktok` ya vuelve sin bucle si está apagada
   (`:70-75`). `continuous-eval` con `enabled=False` gira sin hacer nada y
   escribiría un cierre vacío cada 6 h. **Decisión:** las dos comprueban la
   condición en su `run_*`, escriben `<p>.disabled` y vuelven. Solo si está
   encendida llaman a `run_periodic`; no hace falta un parámetro `enabled`.
   T042 prueba las dos con la condición encendida y comprueba aparte que
   apagadas no escriben cierre.
5. **Los recursos que envuelven el bucle se quedan en `run_*`.** Es el
   `MetaSocialClient` de `meta-social` (`:57`, cerrado en `:82`): se escribe
   `try: await run_periodic(...)` con el `finally: await client.close()`. Lo que
   se crea por pasada (el `MetaClient` de `reservation-templates`) va dentro de
   `pass_fn`.
6. **El estado entre pasadas va en un cierre (`nonlocal`) de `pass_fn`.** Es el
   caso de `warned_on` en `whatsapp-health`, y tampoco necesita parámetro. El
   aviso `meta.graph_version_expiring` pasa **dentro** de la pasada.

   Hoy hay dos bucles que pueden morir en silencio por una línea fuera del
   `try`: `whatsapp-health` en `:66` y `ad-referral-retention` en `:71`.
   `run_periodic` los cierra.
7. **Prefijo de los eventos.** R15 pide a la vez que `name` sea el de
   `bootstrap` (`reminder-cron`) y que `<name>.start` salga «como hoy»
   (`reminder_cron.start`). **Decisión:**
   - El campo `cron` lleva el nombre de `bootstrap`.
   - `.start`, `.stopped` y `.tenant_failed` llevan el prefijo
     `p = name.replace("-", "_")`, sin parámetro.
   - Coincide con el de hoy en 35 de las 44. Cambia en nueve, todas con
     `.start` y `.stopped` (además `.tenant_failed` donde lo hay):

     | Tarea | Prefijo de hoy |
     |---|---|
     | `whatsapp-health-cron` | `whatsapp_health` |
     | `tiktok-token-refresh-cron` | `tiktok_token_refresh` |
     | `memory-versions-retention-cron` | `memory_versions_retention` |
     | `owner-consultation-timeout-sweep` | `owner_consultation_sweep` |
     | `connector-reconcile-cron` | `connector_reconcile` |
     | `partition-maintenance-cron` | `partition_maintenance` |
     | `checkpoint-retention-cron` | `checkpoint_retention` |
     | `data-retention-cron` | `data_retention` |
     | `support-ticket-lifecycle` | `support_ticket_cron` |

   - Cambia también el `.tenant_failed` de `meta-reconciliation`, hoy
     `meta_reconciliation.tenant_failed`.
   - Ninguna alarma los lee (R8). Ninguna prueba los comprueba. El
     2026-12-07 se buscó en los siete `apps/*/tests` (api, channels, desktop,
     edition, mcp, renderer y worker) lo siguiente:
     - un nombre `x.y` con sufijo `start`, `stopped`, `tick`, `tick_failed`,
       `tenant_failed`, `swept`, `tick_done`, `pass`, `ok`, `done`, `fired`,
       `failed`, `error` o `disabled`, cuyo dominio sea de un cron;
     - los nombres de dos puntos de 8 y 9.

     Solo aparece `connector_reconcile.tick_failed`, y en un docstring
     (`apps/api/tests/unit/connectors/test_drop_blank_tools.py:5`).
   - Los eventos de detalle conservan su nombre (`reservation_outbox.batch`,
     `whatsapp_health.quality_changed`…).
   - `.start` conserva sus campos extra (`providers`, `emission_day`,
     `retention_days`, `keep`, `max_age_days`, `tables`, `media_days`…) con
     `start_fields`.
   - `schedule-dispatch` y `memory-versions-retention`, que hoy no escriben
     `.stopped`, pasan a escribirlo.
8. **Eventos por negocio con un sufijo que barre T042.** Se renombran:
   - **`cobranza_reminder_cron.swept`** (`:262`) es el resultado de **cada
     negocio**, no el cierre. Pasa a `cobranza_reminder_cron.tenant`, como
     `reservations_cron.tenant`.
   - **`membership.tick_failed`** (`api/services/service_memberships.py:827`) es
     el fallo de **un negocio**. `tick` (`:796`) se parte en la lista y una
     función por negocio, y el bucle pasa a `each_tenant`. Sale así
     `service_memberships_cron.tenant_failed`.
9. **Qué tiene que barrer T042, y qué no.** El sufijo no basta: hay cierres
   fuera del fichero del cron, cierres con otro sufijo y `.tick_failed` que no
   son del scheduler.
   - **Cierres de pasada que desaparecen** (pasan a `counts`):

     | Evento | Dónde |
     |---|---|
     | `schedule_dispatch_cron.fired` | `:190` |
     | `service_memberships_cron.tick` | `:37` |
     | `wallet_renewal_cron.swept` | `:136` |
     | `expire_credit_cron.swept` | `:114` |
     | `expire_signups_cron.swept` | `:44` |
     | `memory_versions_retention.swept` | `:98` |
     | `owner_fanout_sweep.tick_done` | `:121` |
     | `partition_maintenance.ok` | `:64` |
     | `checkpoint_retention.ok` | `:158` |
     | `data_retention.ok` | `:289` |
     | `usage_alerts_cron.tick` | `:140` |
     | `workflow_pack_cron.tick` | `:26` |
     | `teammate_task_expiry_cron.tick` | `:49` |
     | `reservation_templates_cron.pass` | `:115` |
     | `meta_reconciliation.done` | `:169` |
     | `model_lifecycle.tick` | **`api/services/model_lifecycle.py:879`** |
     | `support.lifecycle.pass` | **`api/services/support_tickets/lifecycle.py:279`** |

     Los dos últimos salen de código de la API, no del fichero del cron:
     quien migre solo los `*_cron.py` no los verá.
   - **Fallos de pasada que desaparecen:** el `<p>.tick_failed` de las 44 (las
     filas de arriba), y cuatro con otro sufijo que la lista de T042 no
     nombra: `partition_maintenance.failed` (`:68`),
     `checkpoint_retention.failed` (`:162`), `data_retention.failed` (`:293`) y
     `memory_versions_retention.error` (`:108`).
   - **`.tick_failed` que no son del scheduler y se quedan:**

     | Evento | Dónde |
     |---|---|
     | `claimer.tick_failed` | `wk/streams/claimer.py:124` |
     | `outbound.dispatcher.tick_failed` | `wk/streams/outbound.py:329` |
     | `owner_outbox.dispatcher.tick_failed` | `wk/streams/owner_outbox.py:96` |
     | `jobs.consumer.tick_failed` | `wk/jobs/consumer.py:406` |
     | `metering.consumer.tick_failed` | `wk/metering/consumer.py:955` |
     | `push.dispatcher.tick_failed` | `wk/push/dispatcher.py:222` |
     | `ad_conversion.dispatcher.tick_failed` | `wk/conversions/dispatcher.py:141` |
     | `grade.consumer.tick_failed` | `wk/streams/grade_consumer.py:236` |
     | `weekly_suggestions_cron.tick_failed` | `wk/streams/weekly_suggestions_cron.py:155`, no arranca |

     También se quedan, fuera de los crons, `.done` y `.ok` como
     `pipeline.run.done` (contrato §1), `schedule.run.done`,
     `tenant.delete.done`, `webhook.meta.handshake.ok` e
     `inbox.audience_cleanup.done`. Este último está en
     `api/services/audience_cleanup.py:157` y lo llama solo el guion
     `apps/api/scripts/release_out_of_audience_waits.py`, que no es una tarea.
   - **Conclusión:** T042 barre los ficheros de las 44 tareas y la lista
     explícita de arriba. No barre todo el repositorio por sufijo.

     Dentro de las pasadas corren más servicios de la API que el inventario no
     abrió: `partner_billing`, `usage_alerts`, `wallet/*`, `attention_live`,
     `inbox_lifecycle`, `reservations/*`, `templates`… Un barrido de
     `apps/api/src` por los siete sufijos solo dio acierto de cron en cuatro
     ficheros. Esos cuatro entran también en T042. T050–T052 tocan los tres primeros:
     - `api/services/model_lifecycle.py`
     - `api/services/support_tickets/lifecycle.py`
     - `api/services/service_memberships.py`
     - `api/packs/cron.py`: no tiene cierre propio, pero corre dentro de
       `workflow-pack-cron`.
10. **`counts` son enteros** (contrato §4), y hoy las pasadas devuelven de
    todo:
    - **listas de nombres:** `partition-maintenance`, y dos de los valores de
      `data-retention`;
    - **un diccionario de listas:** `bag-refill`;
    - **dataclasses:** `ReconciliationReport` y `LifecycleReport`, este con dos
      listas y un diccionario;
    - **`Counter`:** `reservation-templates`;
    - **`Tick`:** por negocio en `reservations`;
    - **un texto:** el `day` de `meta_reconciliation.done`;
    - **nada:** la mayoría.

    La columna «La pasada devuelve → `counts`» fija la clave de cada una. Las
    listas pasan a su longitud. Los nombres (particiones soltadas, despliegues
    retirados) se pierden del cierre; si hacen falta, van en un evento de
    detalle solo cuando la lista no está vacía.
11. **Parámetros de ejemplo que no hacen falta:**
    - **`first_run`:** ninguna espera antes de la primera pasada.
    - **`every` como función:** ninguna calcula el intervalo.
    - **Liderazgo propio:** el candado es único y externo, `run_exclusive`.
    - **Jitter:** las 44 arrancan a la vez al ganar el candado (`leader.py:83`)
      y hoy ya es así; nada lo pide.

    Lo único que se añade es `start_fields`.

#### Firma recomendada

```python
# api/core/periodic.py
PassCounts = Mapping[str, int]

def log_prefix(name: str) -> str:            # "reminder-cron" -> "reminder_cron"
    return name.replace("-", "_")

async def run_periodic(
    name: str,                                # el de SCHEDULER_TASK_NAMES
    every: float,                             # segundos de espera tras cada pasada
    stop: asyncio.Event,
    pass_fn: Callable[[], Awaitable[PassCounts | None]],
    *,
    start_fields: Mapping[str, object] | None = None,
) -> None: ...

async def each_tenant(
    name: str,                                # el de la tarea: da "<p>.tenant_failed"
    tenant_ids: Iterable[uuid.UUID],
    fn: Callable[[uuid.UUID], Awaitable[object]],
    *,
    stop: asyncio.Event | None = None,
) -> dict[str, int]: ...
```

**`run_periodic`** se comporta así:

- **Arranque.** Escribe `<p>.start` con `every` y `start_fields`. La primera
  pasada va al arrancar.
- **Espera.** Tras cada pasada, la espera es `every` o hasta `stop`, con retardo
  fijo, como hoy.
- **Pasada buena.**
  - Con `every ≥ 300`, un `cron.run_complete` `ok` por pasada.
  - Con `every < 300`, acumula `passes`, la suma de `counts` y la
    `duration_ms` más larga, y escribe un `ok` cada 300 s de reloj monotónico.
- **Pasada que lanza `Exception`.** Escribe en el momento un `failed` con el
  objeto `error` (R5) y sigue. Lo acumulado sigue su ventana. El
  `error.message` tiene que llegar a la línea: el filtro
  `"password authentication failed"` de R8 lo busca ahí.
- **Cancelación.** `CancelledError` no se captura: `run_exclusive` cancela la
  familia al perder el candado o al parar (`_cancel_all`,
  `api/core/leader.py:46-50` y `:95`). En un `finally`, `run_periodic` vuelca
  lo acumulado, si hay, y escribe `<p>.stopped`. La pasada cortada no escribe
  cierre: no terminó.
- **`stop` puesto.** Acaba la pasada en curso, vuelca y escribe `<p>.stopped`.
- **Sin E/S al construir la corrutina.** `test_bootstrap_split.py` crea y
  cancela las tareas con un contexto falso.

**`each_tenant`** recibe la función y no es un generador asíncrono. Una
excepción en el cuerpo de un `async for` no entra en el generador, así que no
podría aislar un negocio ni escribir `.tenant_failed`. Por cada negocio:

1. Si `stop` está puesto, corta. Es lo que hacen hoy `ad-referral`,
   `connector-reconcile`, `whatsapp-health`, `tiktok` y `meta-social`.
2. Corre `await fn(tid)` dentro de `tenant_log_scope(tid)` (R14).
3. Con `Exception`, escribe `<p>.tenant_failed` con el objeto `error` y sigue.
   `CancelledError` se propaga.
4. Suma lo que `fn` devuelva si es un `Mapping[str, int]`; cualquier otro valor
   se ignora. Así se reutilizan los `process_tenant` de Reservas, que devuelven
   `Tick`, `int`, un diccionario o `None`.

Devuelve `{"tenants": visitados, "tenant_failed": fallidos, **sumas}`, que la
pasada pasa tal cual (o mezclado) a `counts`.

**No abre la sesión**: varias pasadas abren más de una por negocio
(`agent-sales-poll`, `cobranza`, `continuous-eval`, `ad-referral`). Abrirla es
cosa de `fn`. `pass_over_tenants` (`reservations_cron.py:105`) conserva su firma
y su `Roster`, y por dentro llama a `each_tenant` con una `fn` que abre
`tenant_scoped_session`.

#### Las tres alarmas (no cambian de nombre; T003)

| Evento | Dónde sale | Qué hace con la migración |
|---|---|---|
| `ops.meta_reconciliation` | `wk/streams/meta_reconciliation_cron.py:181-182`: `log.error` en `:181`, literal en `:182`, dentro de `_alert`, que llama `reconcile_day` (`:167`) solo si hay diferencias | Se queda como detalle **dentro** de la pasada de `meta-reconciliation-cron`; el cierre `meta_reconciliation.done` pasa a `counts` |
| `platform_alert` | `wk/streams/platform_watcher.py:365-366`: `log.error` en `:365`, literal en `:366`, en `_notify`, que llama `process_tick` (`:391`) | Se queda como detalle **dentro** de la pasada de `platform-watcher` |
| `leader.term_failed` | `api/core/leader.py:105`: `log.warning`, literal en la misma línea, en el `except` de `run_exclusive` | Lo escribe `run_exclusive`, que no es una tarea de `SCHEDULER_TASK_NAMES`; la arranca `scheduler-leader` (`bootstrap:749-762`). No se migra ni cambia |

## R16. Sin dependencias nuevas

HMAC y SHA-256 son de la biblioteca estándar; `ProcessorFormatter` y
`bound_contextvars` vienen en structlog ≥ 24.4, que ya está declarado en los
dos `pyproject.toml`. Ninguna licencia que leer.
