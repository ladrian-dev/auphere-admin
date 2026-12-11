# Logs

Todo proceso de las imágenes `api` y `worker` escribe sus logs por **una misma
cadena**, que vive en `apps/api/src/nexus_api/core/log_pipeline.py`. La montan
las dos `configure_logging()`: la de `nexus_api/logging.py` y la de
`nexus_worker/logging.py`. Sale una línea JSON por evento a la salida estándar:
CloudWatch en staging y prod, y consola legible en local (`environment = dev`).

La cadena garantiza cuatro cosas, escriba quien escriba la línea:

- **El cliente final no aparece en claro.** Su teléfono, su identificador de
  canal y el `wamid` salen como seudónimo.
- **Toda línea de un negocio dice de qué negocio es.**
- **Un error sale entero:** su tipo, su mensaje y su traza. La excepción es una
  zona sin texto, donde el mensaje se omite.
- **Toda línea lleva la versión desplegada.**

Viene de la spec 096 (`specs/096-logs-limpios/`). Lo que sale está fijado en
dos contratos, que mandan sobre este documento si alguna vez discrepan:

- [forma de una línea](../specs/096-logs-limpios/contracts/log-record.md): los
  campos de toda línea, el objeto `error`, `http.request` y el seudónimo;
- [eventos de cierre](../specs/096-logs-limpios/contracts/events.md):
  `inbound.outcome`, `outbound.outcome`, `tool.call_complete`,
  `cron.run_complete` y `llm.call_complete`.

Las listas cerradas, es decir los campos con seudónimo, los exentos y las zonas
sin texto, están en el [modelo de
datos](../specs/096-logs-limpios/data-model.md).

## Qué hace la cadena

```
merge_contextvars → add_log_level → TimeStamper → add_version
  → error_fields → coerce_values → pseudonymize → mask_identifiers
  → JSON (consola en dev)
```

| Paso | Qué hace |
|---|---|
| `merge_contextvars` | Añade lo fijado en el contexto: `tenant_id`, `channel_id`, `request_id`, `turn_id`… |
| `add_version` | `version` = `NEXUS_GIT_SHA`, o `unknown` sin ella. Los dos `deploy-*.yml` lo pasan como `--build-arg` |
| `error_fields` | Monta el objeto `error` (`kind`, `message`, `stack`, `code`) y aplica las zonas sin texto. Sustituye a `format_exc_info`: ya no hay campo `exception` |
| `coerce_values` | Pasa a texto todo lo que no sea JSON nativo (UUID, modelos, excepciones), para que la red lo vea. Un `Decimal` pasa a número |
| `pseudonymize` | Sustituye por seudónimo los campos del cliente final, por nombre, y lo que va tras `:user:` en un `thread_id` |
| `mask_identifiers` | Recorre todo texto, también `error.message`, `error.stack`, listas y diccionarios, y sustituye las secuencias con forma de teléfono y los `wamid.` |

Las líneas de `logging` estándar (uvicorn, asyncpg, SQLAlchemy, módulos con
`extra={…}`) pasan por los mismos pasos: un `ProcessorFormatter` en el
manejador raíz. Llevan además `logger`, con el nombre de su logger.

Otras piezas que la acompañan:

- **`hide_parameters=True`** en los tres `create_async_engine` de `db/base.py`.
- **Errores de Postgres.** Postgres repite el valor rechazado en su mensaje
  (`DETAIL`, `invalid input syntax…`). Por eso un error con `sqlstate` en la
  cadena se resume a su tipo, `sqlstate`, restricción, tabla y columna. Se
  exceptúan las clases 08, 28, 40, 53, 57 y 58, que se leen tal cual: entre
  ellas va `password authentication failed`, que busca una alarma de prod.
- **uvicorn no escribe su línea de acceso** (`--no-access-log` y
  `uvicorn.access` en `WARNING`). La sustituye `http.request`.
- **pgbouncer** no escribe conexiones, desconexiones ni estadísticas
  (`LOG_CONNECTIONS`, `LOG_DISCONNECTIONS` y `LOG_STATS` a `"0"` en
  `infra/terraform/20-services/pgbouncer.tf`). Sus errores siguen saliendo,
  también los logins fallidos.

## Cómo escribir un log

```python
import structlog

log = structlog.get_logger(__name__)

log.info("booking.created", booking_id=str(booking.id), slot=slot.isoformat())
```

- **Nombre del evento:** `dominio.accion`, en minúsculas y literal en la
  llamada. Varias pruebas leen los nombres del código.
- **Nada de `**kwargs`** en un evento con contrato. Las pruebas de catálogo no
  pueden ver qué pasa.
- **Nombres reservados.** `version`, `http`, `logger` y `error` los escribe la
  cadena: no se pasan con otro sentido.
  - La versión de otra cosa va como `app_version=`, `config_version=` o
    `graph_version=`.
  - Lo vigila `tests/unit/test_096_log_call_names.py`.
- **Ni texto del cliente ni del modelo.** No van el mensaje, la respuesta, los
  argumentos de una herramienta ni el cuerpo de un proveedor. Si hace falta,
  la longitud: `raw_length=`.

### Pasar un error

| Argumento | Para qué |
|---|---|
| `error=exc` | La excepción. **Nunca** `str(exc)`, `repr(exc)` ni un f-string con ella |
| `error_kind="Timeout"` | Solo el tipo, sin mensaje (lo que antes era `error=type(exc).__name__`) |
| `error="texto"` | Un error sin excepción |
| `error_code="131026"` | Código del proveedor (Meta, OpenAI, Stripe…) o uno propio |

Con `log.exception(...)` dentro de un `except`, la excepción viva va sola al
objeto `error`. `tests/isolation/test_096_log_calls_pass_no_exception_text.py`
barre que el texto de una excepción no llegue a un log por otro camino. Lo ve
también si pasa antes por una variable, como en `msg = str(exc)` seguido de
`detail=msg`.

## El negocio en cada línea

| Dónde | Cómo |
|---|---|
| API, en una petición | `bind_tenant(tenant_id, channel_id)` cuando se resuelve el negocio. `LoggingContextMiddleware` limpia al acabar |
| Worker, o un servicio de la API que recorre negocios | `with tenant_log_scope(tenant_id, channel_id):` alrededor de la unidad de trabajo |
| Una tarea periódica que recorre negocios | `each_tenant(...)`, que pone `tenant_log_scope` por negocio. Ver más abajo |

`tenant_log_scope` (`nexus_api/core/logging_context.py`) fija siempre las dos
claves y al salir deja lo que había. Si un negocio no tiene canal, oculta el
canal de fuera: así la entrada de B no sale con el canal de A. Una tarea que
se crea dentro lo hereda.

En el worker no se llama a `bind_contextvars`: sus tareas atienden a varios
negocios seguidos en el mismo contexto, y un `bind` arrastraría el negocio
anterior.

**Regla práctica.** Todo `tenant_scoped_session(` dentro de una tarea periódica
va dentro de `each_tenant` o de `tenant_log_scope`. Lo comprueba
`apps/worker/tests/unit/test_periodic_tasks.py`.

## El seudónimo

`p_` seguido de 16 caracteres hexadecimales:
`HMAC-SHA256(NEXUS_LOG_PSEUDONYM_KEY, identificador)[:16]`. Un mismo cliente da
siempre el mismo seudónimo, así que se puede agrupar y buscar por él sin ver el
número.

- **Por nombre de campo.** `recipient`, `to`, `phone`, `owner_phone`, `wamid`,
  `provider_message_id`, `user_id`, `wa_id`, `psid`… Se sustituye el valor
  entero. Un teléfono se normaliza a solo sus dígitos; un BSUID (`ES.…`) y un
  identificador de Instagram, Messenger o TikTok van tal cual. La lista
  completa está en `data-model.md` §1.
- **`thread_id`.** Solo lo que va tras `:user:`, también dentro de cualquier
  texto.
- **En cualquier texto.** Toda secuencia de 8 a 20 dígitos que no esté pegada a
  una letra, otro dígito, `-` o `_`, también con `+` o con prefijo de BSUID
  delante. Y todo `wamid.…`.

**Campos exentos.** La red no entra en los identificadores del propio negocio,
de Meta o técnicos, porque algunos tienen forma de teléfono: el número del
negocio **es** un E.164. Son, por ejemplo, `phone_number_id`, `display_phone`,
`from_phone`, `channel_phone`, `waba_id`, `tenant_id`, `turn_id` y
`error_code`. La lista está en `data-model.md` §2, y una prueba la compara con
la del código.

Para registrar el número de un **negocio**, usa un campo exento
(`channel_phone=`, `display_phone=`). Si lo pasas como `phone=`, sale como
seudónimo.

**La clave.** Es `NEXUS_LOG_PSEUDONYM_KEY`, que viene del secreto
`nexus/<ws>/log-pseudonym` por `valueFrom` y llega a las cinco tareas y a la de
migración.

- En `staging`, `production` o `prod`, la API y el worker **no arrancan** sin
  ella, ni con la de desarrollo (`DEV_LOG_PSEUDONYM_KEY`, en `config.py`). En
  `ci` y en local arrancan con la de desarrollo.
- Rotarla rompe la continuidad de los seudónimos desde ese momento. No hay nada
  que migrar.
- Para buscar a un cliente concreto, calcula su seudónimo con la clave de ese
  entorno y la fórmula de `pseudonym()` (`log_pipeline.py`), y busca el `p_…`
  en los logs.

## Zonas sin texto

Mientras se ejecuta una herramienta, se validan sus argumentos o se llama a un
modelo, el mensaje de un error puede ser texto del cliente. Dentro de
`no_text_zone()`, `error.message` sale vacío y `error.stack` solo con marcos y
tipos. La excepción que sale de la zona queda marcada, y cualquier log
posterior que la registre, o que registre otra que la encadene, la trata igual.

Hoy se abre en tres sitios:

- `MCPRegistry.dispatch`;
- `_dispatch_memory_tool`, en `runtime/pipeline.py`;
- el ayudante `llm_call(...)`.

Una llamada nueva a un modelo va por `llm_call` (`nexus_api/core/llm_call.py`),
y con eso hereda la zona y su `llm.call_complete`. Una llamada nueva a un
sistema de fuera que devuelva texto de clientes abre `no_text_zone()`.

## Eventos de cierre

Cada unidad de trabajo acaba con **un** evento que dice cómo acabó, en
`outcome`, con valores de una lista cerrada:

| Evento | Uno por | Lo escribe |
|---|---|---|
| `inbound.outcome` | mensaje entrante | consumidor del worker (`runner`) |
| `outbound.outcome` | mensaje saliente | despachador de salida (`egress`) |
| `tool.call_complete` | llamada a una herramienta | `MCPRegistry.dispatch` y la herramienta de memoria |
| `llm.call_complete` | llamada lógica al modelo, con todos sus intentos | `llm_call(...)` |
| `cron.run_complete` | pasada de una tarea periódica | `run_periodic(...)` |

Los campos de cada uno y los eventos a los que sustituyen están en
[events.md](../specs/096-logs-limpios/contracts/events.md). Añadir un campo a
uno de ellos es cambiar ese contrato: lo barre
`tests/isolation/test_096_closing_events.py`.

### Cuándo responde el agente (spec 102)

Lo que el agente decide no hacer también deja rastro, sin texto del cliente:

- **`inbound.outcome`** con `no_turn`: `reaction`, `edit` o `delete` (más
  `has_target`, si el cambio encontró su mensaje), además de `opted_out`.
- **`pipeline.run.done`** con `outcome` y `reason`: `replied`, `gated`, y los
  que no guardan respuesta: `discarded` (`new_message`, `edit`, `delete`, con
  `streak`), `gated_mid_turn` (`human_takeover`, `paused`) y `silent`
  (`closing`, `unreadable_repeat`).
- **`turn.discarded`**: el borrador descartado, con su motivo y el contador.
- **`turn.silence_decision`**: en cada turno en que se pidió `silent` (modo
  `shadow` u `on`): `mode`, `silent`, `vetoed`, `veto` y `applied`, también con
  `silent=false`.
- **`outbound.outcome`** `human_takeover` o `paused`, en `info`: una respuesta
  del agente que ya no salió porque una persona tomó la conversación o algo
  quedó en pausa.

Por conversación, el motivo queda además en `messages.no_reply_reason`.

### Una tarea periódica

Toda tarea periódica del `scheduler` va por `run_periodic`
(`nexus_api/core/periodic.py`). Ninguna escribe sus propios `.tick`, `.swept`,
`.ok` ni `.done`.

```python
from nexus_api.core.periodic import each_tenant, run_periodic


async def run_reminder_cron(*, stop: asyncio.Event, tick_seconds: float = 30.0) -> None:
    sm = get_sessionmaker()
    await run_periodic("reminder-cron", tick_seconds, stop, lambda: _process_pending(sm, stop))


async def _process_pending(sm, stop) -> dict[str, int]:
    tenant_ids = ...  # los negocios activos

    async def one(tid: uuid.UUID) -> None:
        async with sm() as session, tenant_scoped_session(session, tid):
            await _dispatch_tenant_reminders(session, tid)

    swept: dict[str, int] = await each_tenant("reminder-cron", tenant_ids, one, stop=stop)
    return swept
```

- **El nombre** es el de la tarea en `SCHEDULER_TASK_NAMES`
  (`apps/worker/src/nexus_worker/bootstrap.py`), con guiones. Una tarea nueva
  se añade a los dos sitios. Por olvidar el contrato de nombres rompió dos veces
  la tubería.
- **`run_periodic`** escribe `<p>.start` al arrancar y `<p>.stopped` al parar.
  `<p>` es el nombre con guiones bajos.
  - Por pasada escribe `cron.run_complete`. Una pasada fallida sale en el
    momento, con `outcome="failed"` y el objeto `error`.
  - Si la tarea corre más a menudo que cada 300 s, las pasadas buenas se
    agrupan en un `ok` cada 300 s, con `counts` sumados.
- **La pasada** devuelve sus recuentos como un diccionario de enteros
  (`sent`, `expired`…), o `None`. Lo que no sea entero se descarta.
- **`pass_fn`** es una lambda o un cierre, no la función directa: así las
  pruebas que sustituyen una global del módulo siguen funcionando.
- **`each_tenant`** corre `fn` por negocio, dentro de `tenant_log_scope`.
  - Si un negocio lanza, escribe `<p>.tenant_failed` y sigue con el siguiente.
  - Devuelve `tenants`, `tenant_failed` y la suma de los enteros que devuelva
    `fn`.
  - No abre la sesión: eso es cosa de `fn`.
- **Una tarea apagada por configuración** lo mira antes de `run_periodic`,
  escribe `<p>.disabled` y vuelve.
- **Lo que hay que cerrar al parar** (un cliente HTTP) va en un
  `try/finally` alrededor de `run_periodic`.

## `http.request`

`LoggingContextMiddleware` escribe una línea por petición, con `http.method`,
`http.route`, `http.status_code` y `duration_ms`.

- `http.route` es la **plantilla** (`/v2/conversations/{conversation_id}`), o
  `unmatched`. Nunca lleva la ruta concreta, la consulta, las cabeceras ni el
  cuerpo.
- Una excepción no controlada sale con estado 500.
- Las rutas `/health*` no escriben nada si responden con estado < 400.

## Cómo se prueba

**`capture_rendered()`** (`log_pipeline.py`) monta la cadena real sobre un
búfer y devuelve las líneas ya renderizadas, como diccionarios. Al salir
restaura la configuración anterior. Es lo que usan las pruebas que miran lo que
de verdad sale:

```python
from nexus_api.core.log_pipeline import capture_rendered

with capture_rendered() as out:
    log.info("x.y", phone="+34 600 000 000")
assert out.lines[0]["phone"].startswith("p_")
```

Las pruebas de la spec:

| Prueba | Qué comprueba |
|---|---|
| `tests/unit/test_log_pipeline.py` | Cada paso de la cadena, el seudónimo, las zonas, los errores de Postgres y que las listas del código coinciden con `data-model.md` |
| `tests/isolation/test_096_logs_carry_no_customer_id.py` | Turnos de verdad, de dos negocios y de cada canal: ningún identificador del cliente en claro en la salida renderizada |
| `tests/isolation/test_096_logs_carry_no_message_text.py` | Un texto centinela del cliente, del modelo y de una herramienta que falla no aparece en ningún log |
| `tests/isolation/test_096_turn_logs_carry_their_tenant.py` | Líneas de sondeo sin negocio, desde cada unidad de trabajo de un turno, salen con su `tenant_id` |
| `tests/isolation/test_096_log_calls_pass_no_exception_text.py` | Ninguna llamada de log pasa el texto de una excepción |
| `tests/isolation/test_096_closing_events.py` | Los eventos de cierre cumplen `events.md` |
| `tests/unit/test_096_log_call_names.py` | Nadie pasa `version=`, `http=` ni `logger=`, y el tipo de un error va en `error_kind=` |
| `tests/unit/test_http_request_log.py` | `http.request` |
| `tests/unit/test_periodic.py` y `apps/worker/tests/unit/test_periodic_tasks.py` | `run_periodic`, `each_tenant`, y que las 44 tareas periódicas van por ellos |
| `tests/unit/test_096_infra_logs.py` | Los `Dockerfile` y Terraform: `NEXUS_GIT_SHA`, el secreto y pgbouncer |
| `tests/unit/test_096_alarm_inputs.py` | Los eventos que leen las alarmas de prod siguen emitiéndose con su nombre |

Las rutas sin `apps/...` son de `apps/api`.

## Lo que no cubre

Está en `data-model.md` §5:

- **Un nombre o una dirección en el texto de error de un proveedor**, registrado
  fuera de una zona sin texto. La red de dígitos no ve nombres.
- **El texto de una excepción que cruza de una función a otra**, o que va en el
  formato (`log.x("… %s", exc)`).
- **Un teléfono con separadores en un texto libre** (`+34 600 111 222`). La red
  solo ve dígitos seguidos.
- **Los correos de usuarios de la consola y del panel.** Son personas, pero no
  clientes finales.

La segunda red es el Sensitive Data Scanner de Datadog (spec 099): tapa en
Datadog teléfonos, correos, IBAN, tarjetas, DNI y claves que se cuelen. En
CloudWatch no hay segunda red.

## Las URL

Desde la spec 099, el paso `strip_url_secrets` (detrás de `coerce_values`)
quita de **toda** URL las credenciales (`usuario:clave@`), la consulta y el
fragmento, y deja `?…`: una URL de un medio de Meta lleva la firma en la
consulta y abre el fichero del cliente final. Vale para cualquier campo, también
`event`, `error.message` y `error.stack`. Si un log necesita citar una URL
a propósito, `log_pipeline.redact_url(url)` hace lo mismo en origen.

Tampoco salen líneas sueltas: los avisos de `warnings` entran por el logger
`py.warnings`, LiteLLM no escribe su aviso de depuración, Alembic usa la cadena
y la tarea de migración escribe JSON (`log_event` en `release.sh`). Un `print`
en código que corre en las imágenes es un fallo: llega a Datadog sin servicio,
nivel ni versión.

## Dónde se leen

Hasta la spec 099, solo en CloudWatch (`/nexus/<entorno>/<servicio>`). Con el
enrutador de logs encendido (`log_router_enabled`, `20-services`), cada línea va
a **dos** sitios: a CloudWatch, idéntica a la de antes (los filtros de métricas
de las alarmas siguen casando), y a Datadog EU1, con `service`, `env` y
`version`. Cómo se enciende, qué se guarda y cómo se apaga:
[`docs/datadog.md`](datadog.md).
