# Plan de implementación: logs limpios

**Rama**: `096-logs-limpios` | **Fecha**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Entrada**: la spec de `specs/096-logs-limpios/spec.md`, spec A1 de
[[ADR-051-observabilidad-en-datadog]].

## Resumen

Los logs de las imágenes `api` y `worker` pasan por **una sola cadena de
procesadores** (`nexus_api/core/log_pipeline.py`), también las líneas de
`logging` estándar. Esa cadena:

- pone la versión;
- separa el error en `error.kind`, `error.message` y `error.stack`;
- convierte a texto lo que no lo es;
- sustituye el identificador del cliente final por un HMAC con clave propia,
  por nombre de campo y con una red sobre todo texto (dígitos, BSUID, `wamid`,
  `thread_id`).

Alrededor de la cadena:

- **Zonas sin texto.** Dentro de una herramienta o de una llamada al modelo,
  los errores pierden el mensaje.
- **El negocio en el worker.** `tenant_id` y `channel_id` entran en el contexto
  con un único ayudante que restaura al salir (`bound_contextvars`), en cada
  sitio donde empieza el trabajo de un negocio.
- **Peticiones HTTP.** La API escribe un `http.request` por petición con la
  plantilla de la ruta y calla los health checks en verde.
- **Eventos de cierre.** Cinco eventos sustituyen a los sueltos de hoy. Los de
  los crons los escribe un bucle común nuevo, `run_periodic`, por el que pasan
  las más de 40 tareas periódicas del `scheduler`.
- **pgbouncer** deja de escribir conexiones y estadísticas.

La investigación está en [research.md](research.md) (R1–R16); los contratos, en
[contracts/](contracts/); las listas de campos, en [data-model.md](data-model.md).

## Contexto técnico

**Lenguaje/versión**: Python 3.11 (api y worker); HCL de Terraform; Dockerfile.

**Dependencias principales**: FastAPI/Starlette, structlog ≥ 24.4
(`ProcessorFormatter`, `ExtraAdder`, `bound_contextvars`), SQLAlchemy async,
LiteLLM, `hmac`/`hashlib` de la biblioteca estándar. Ninguna nueva.

**Almacenamiento**: ninguno. El seudónimo no se guarda; la clave vive en Secrets
Manager (`nexus/<ws>/log-pseudonym`).

**Pruebas**: pytest. Las de aislamiento en `apps/api/tests/isolation/`, que
bloquean el merge; las unitarias del worker en `apps/worker/tests/unit/`,
lanzadas desde el proyecto de la API, como en `scripts/verify.sh`.

**Plataforma**: ECS Fargate en eu-south-2 (`api`, `runner`, `scheduler`,
`egress`, `metering`, la tarea de migración y pgbouncer). Logs a CloudWatch por
`awslogs`, hasta que A2 ponga FireLens.

**Tipo de proyecto**: servicio web y workers del monorepo.

**Objetivos de rendimiento**: la cadena no añade latencia apreciable a un turno.
Se mide en una prueba con 10.000 líneas típicas. Se acepta si una línea cuesta
menos de 4 veces lo que costaba por la cadena de antes (structlog con JSON, sin
limpieza), medidas las dos en el mismo proceso con tiempo de CPU del hilo.

*Enmienda del 2026-12-09 (T064).*
- Antes el tope era de 50 µs de media por línea. Se cumplía en el Mac (18,4 µs)
  y no en el runner de `ci` (69,3 µs), más parecido a Fargate.
- Un tope de reloj absoluto en una máquina compartida falla a ratos con
  cualquier cifra. La proporción medida en local (ARM) es de 2,7 veces, con
  Python 3.11 y con 3.12, también con la máquina cargada. En el runner de
  `ci` (x86), 2,96 veces (70,4 µs frente a 23,8, run 48272718706): el tope de
  4 se queda.
- En µs, una línea en el runner cuesta del orden de 70: un turno con unas
  decenas de líneas suma milisegundos, frente a los segundos de cada llamada
  al modelo.
- La prueba deja las dos cifras en el junit.

**Restricciones**:

- no se cambia el comportamiento de ningún flujo de negocio, solo lo que
  escribe;
- no se toca lo que leen los filtros de métricas de CloudWatch (research R8);
- ninguna prueba de aislamiento existente cambia de aserciones, salvo `test_78`,
  que pasa a buscar el evento nuevo (9.2).

**Escala/alcance**: 1.153 llamadas de log, 273 que pasan texto de excepción (y 21 que leen
un atributo de texto suyo), 47
con `**kwargs`, más de 40 tareas periódicas, 3 webhooks y más de 10 consumidores
de stream con varios negocios en la misma tarea (research R14).

## Constitution Check

*Antes de la Fase 0 y otra vez después del diseño: las dos en verde.*

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento entre tenants; `tenant_id` del contexto, nunca del llamante; whitelist exhaustiva | ☑ | Toca la garantía 6, y la refuerza. El fichero de `test_49` se reorganiza (su escáner pasa a `_event_sweep.py`) sin tocar sus aserciones. `tenant_id` sale de la entrada del stream o de la fila, nunca de un argumento externo. Pruebas que **barren** la salida renderizada, no sitios conocidos: `test_096_logs_carry_no_customer_id.py`, `test_096_turn_logs_carry_their_tenant.py`, `test_096_logs_carry_no_message_text.py`, `test_096_log_calls_pass_no_exception_text.py`, `test_096_closing_events.py`. La garantía 8 (dos clientes del mismo negocio) no cambia: el seudónimo no da acceso a nada |
| II | Corte por superficie de confianza; no se abre una nueva sin agotar la actual | ☑ | La spec declara «ninguna nueva»: es un cambio interno del backend |
| III | Lo leído es dato, nunca instrucción | ☑ | No cambia qué ve el agente. Además, el texto leído deja de llegar a los logs (criterios 1.7 y 4.4) |
| IV | Acción `mutates` con aprobación durable | ☑ | No añade acciones. `tool.approval` se queda como está |
| V | Estados honestos; la ausencia se diseña | ☑ | No hay interfaz. Los eventos de cierre dicen el resultado real de cada paso, también los dos finales de envío que hoy no dejan rastro |
| VI | Por API `console.*`, nunca navegando la consola | ☑ | No aplica: no hay agente que opere la plataforma |
| VII | Test primero; nada de `skip` | ☑ | Cada fase y cada historia de `tasks.md` empieza por sus pruebas, que se ven en rojo antes de tocar código. Las de aislamiento corren con la cadena real (research R9) |
| VIII | Licencias leídas enteras | ☑ | Ninguna dependencia nueva (research R16) |
| IX | La KB es dueña del porqué | ☑ | [[ADR-051-observabilidad-en-datadog]] enlaza a `specs/096-logs-limpios/` y la spec la cita |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** — ¿qué garantías toca? | **6, Log + trace tagging**. Más la privacidad del cliente final, que se prueba igual | Cinco pruebas nuevas en `apps/api/tests/isolation/`: `test_096_logs_carry_no_customer_id.py` (8.1), `test_096_turn_logs_carry_their_tenant.py` (8.2), `test_096_logs_carry_no_message_text.py` (8.3), `test_096_log_calls_pass_no_exception_text.py` (1.7 y 4.4, barrido estático) y `test_096_closing_events.py` (7.7). Siguen en verde sin cambiar sus aserciones: `test_6`, `test_49`, `test_076`, `test_tokens_stay_out_of_request_logs` y `test_billing_logs_carry_no_card`. `test_78` cambia `outbound.dispatcher.blocked_membership` por `outbound.outcome` con ese resultado, sin debilitar lo que comprueba (9.2) |
| **Licencias** — ¿qué dependencia nueva entra? | Ninguna | — |
| **Medidor** — ¿qué gasta y dónde lo ve el partner? | Nada: no llama a modelos ni a servicios de pago | — |

## Diseño

### 1. La cadena común (R1, R2, R5, R6, R10, R13)

`nexus_api/core/log_pipeline.py` expone `configure(service: str, *, dev: bool)`
y lo llaman las dos `configure_logging()`. Orden de los procesadores:

1. `merge_contextvars`, `add_log_level`, `TimeStamper(iso, utc)`.
2. `add_version`: `version` desde `NEXUS_GIT_SHA`, o `unknown`.
3. `error_fields`: el objeto `error` y la zona sin texto, también para una
   excepción marcada al salir de una zona. Sustituye a `format_exc_info`.
4. `coerce_values`: a texto todo lo que no sea JSON nativo.
5. `pseudonymize`: los campos de `data-model.md` §1 y la regla de `thread_id`.
6. `mask_identifiers`: la red sobre todo texto, salvo los campos exentos
   (`data-model.md` §2).
7. El renderizador: JSON, o consola en dev.

Para las líneas de `logging` estándar, un `ProcessorFormatter` en el manejador
raíz con `foreign_pre_chain` (los pasos 1–6 más `ExtraAdder`), así que uvicorn,
asyncpg, SQLAlchemy y los cuatro módulos que usan `extra={…}` pasan por lo
mismo.

Otros cambios de esta parte:

- **La clave.** `Settings.log_pseudonym_key` y un validador que falla el
  arranque en `staging`, `production` o `prod` sin clave o con la de
  desarrollo (no en `ci`, que arranca la tubería). Entra en
  `_set_prod_secrets` de `test_config.py`.
- **Parámetros de SQL.** `hide_parameters=True` en los tres
  `create_async_engine` de `db/base.py`.
- **Llamadas de origen.** Se cambian las de `data-model.md` §1; el texto de
  excepción (273 llamadas, más 21 lecturas de un atributo de texto) pasa a `error=exc`; `error=type(exc).__name__` (94)
  y sus variantes con otro nombre (24) pasan a `error_kind=`; las 5 llamadas con
  `version=` cambian de nombre. `test_096_log_calls_pass_no_exception_text.py`
  barre que no vuelva `str(exc)` a un log.
- **Enmascaradores retirados en logs.** `owner_channel_flow._mask_phone` y
  `direct_messages.mask_phone` dejan de usarse en logs; el segundo sigue para
  la respuesta de `admin/send_only.py`.

### 2. `http.request` (R4)

En `LoggingContextMiddleware`:

- toma la hora al entrar;
- al salir, suelta `method` y `path` del contexto y escribe `http.request`;
- con una excepción, escribe estado 500 y la vuelve a lanzar;
- en las rutas `/health*` con estado < 400 no escribe nada.

Además, `--no-access-log` en el `CMD` de `apps/api/Dockerfile` y
`uvicorn.access` a `WARNING`. `RedactAccessLog` y el `path` del contexto se
quedan (spec 052).

### 3. El negocio en el worker (R14)

`tenant_log_scope(tenant_id, channel_id=None)` en `nexus_api/core/logging_context.py`, junto a `bind_tenant` (lo usan el worker y los servicios de la API que recorren negocios dentro de un cron, como `service_memberships`).
Se pone en los sitios de la tabla de R14. En el worker no queda ninguna llamada
a `bind_contextvars`; una prueba lo barre. El docstring de
`nexus_worker/logging.py` pasa a decir lo que hace.

### 4. Los eventos de cierre (R11, R15, contrato [events.md](contracts/events.md))

| Evento | Dónde se escribe | Qué deja de escribirse |
|---|---|---|
| `inbound.outcome` | `accept_inbound` (duplicado, sin turno, negocio desconocido) y `_apply_gate`/`_open_turn` (por mensaje); `pipeline.run.done` gana `outcome` | `pipeline.skipped.*`, `inbound.persisted` |
| `outbound.outcome` | Cada final de `_send_one` y `_handle_send_exception`, también `unsupported_channel` y `token_revoked` | los 13 finales de `outbound.dispatcher.*` |
| `tool.call_complete` | `MCPRegistry.dispatch` (con su zona sin texto) y `_dispatch_memory_tool` | `tool.error`, `tool.run_failed` |
| `llm.call_complete` | Un ayudante `llm_call(...)` (gestor de contexto: mide, abre la zona y escribe al salir) alrededor de `_call_with_resilience`, `_routed`, los dos `astream_*` y las cinco llamadas directas a LiteLLM. `_record_call` deja de escribirlo y sigue con la medición | `llm.all_attempts_exhausted`, el `llm.call_complete` por intento |
| `cron.run_complete` | `run_periodic` en `nexus_api/core/periodic.py` (también hay bucles periódicos en la API: el drenador de eventos de aislamiento, `core/metrics.py:173`); migran todas las tareas periódicas del `scheduler`, también `wallet_crons._loop` y `run_for_reservation_tenants` | `<cron>.tick`, `.swept`, `.tick_failed`, `.ok`, `.done`, `.pass`, `.tick_done` |

El escáner de `test_49` pasa a `tests/isolation/_event_sweep.py` sin cambiar
sus aserciones, y lo usan `test_49` y `test_096_closing_events.py`. La fila de
`inbound.persisted` del catálogo de la 047 gana una nota («ya no se emite: lo
sustituye `inbound.outcome`, spec 096»). `test_49` sigue leyéndola y sigue en
verde.

### 5. Infraestructura (R3, R6, R7)

- `apps/worker/Dockerfile`: `ARG`/`ENV NEXUS_GIT_SHA=unknown` en la etapa final.
- `infra/terraform/20-services`:
  - un `data "aws_secretsmanager_secret" "log_pseudonym"`;
  - su `valueFrom` en `local.secrets` (llega a las cinco tareas y a la de
    migración);
  - su ARN en `execution_secrets`;
  - `LOG_CONNECTIONS=0`, `LOG_DISCONNECTIONS=0` y `LOG_STATS=0` en
    `pgbouncer.tf`.
- Los dos secretos (staging y prod) los crea Luis a la vez, en texto plano,
  con un comando que genera el valor en su máquina (`openssl rand -hex 32`) y
  no lo muestra. El comando va en `tasks.md`.

### 6. Documentación

- **`docs/logs.md`, nuevo.** El subsistema de logs no tenía documento: qué
  escribe la cadena, el seudónimo y su clave, las zonas sin texto, cómo fijar
  el negocio, cómo se escribe un evento de cierre y cómo se prueba. Enlaza a
  los contratos de esta spec.
- **`nexus_worker/logging.py`.** Docstring corregido.
- **Catálogo de la 047.** Nota en la fila de `inbound.persisted`.

### Orden de despliegue

Lo que bloquea a lo que:

1. **Secretos.** Luis crea `nexus/staging/log-pseudonym` y
   `nexus/prod/log-pseudonym`.
2. **Terraform en staging, antes de fusionar en `develop`.** `terraform plan`
   de `20-services` limitado a las definiciones de tarea, pgbouncer y el
   permiso. **Se lee el diff y solo pueden aparecer** el `valueFrom` nuevo, las
   tres variables de pgbouncer y el ARN en el permiso. Si sale cualquier otra
   cosa, se para. Después, el `apply`. Las tareas vuelven a arrancar con la
   imagen de siempre y una variable que aún nadie lee: no cambia nada. **La
   fase 2 de `tasks.md`, que lleva ese Terraform, se fusiona en `develop` justo
   después**, antes de cualquier historia: si no, un `apply` posterior desde
   `develop` quitaría la variable, y con la Historia 1 fusionada staging no
   arrancaría.
3. **Fusión en `develop`.** El despliegue construye las dos imágenes con el
   commit, migra y rueda.
4. **Comprobaciones en staging** de `quickstart.md` §3.
5. **Producción: excepción acotada** (decidida el 2026-12-07; Luis la delegó:
   «con respecto a terraform toma tu la decisión»). El primer paso del paso a
   producción, justo antes de fusionar en `main`, es el `apply` de prod con los
   mismos `-target` y la misma condición de parada que en staging. Se descarta
   lo de los revisores obligatorios: añade una aprobación a todo despliegue
   futuro para resolver uno solo, y es un ajuste de la cuenta de GitHub que no
   hace falta. El `apply` reinicia los cinco servicios y pgbouncer con la
   imagen que ya corre: se hace a una hora tranquila. Antes, el planteamiento
   era este: el orden seguro es el mismo
   (secreto, `apply`, imagen), pero la regla vigente es no tocar nada de prod,
   tampoco Terraform, antes de `main`. Hay dos salidas:
   - una excepción acotada: aplicar en prod, justo antes de fusionar en
     `main`, solo el `valueFrom` y el permiso. No es del todo inerte: registra
     revisiones nuevas de las definiciones de tarea y reinicia los cinco
     servicios con la imagen `prod` que ya corre (mismo código, una variable
     más que ese código ignora);
   - poner revisores obligatorios en el entorno `production` de GitHub (el
     comentario de `deploy-prod.yml:36` lo prevé), para que haya una ventana
     entre la fusión y el despliegue en la que aplicar.

   Si el orden falla (fusión sin `apply`), lo peor es un despliegue abortado,
   no una caída: la tarea de migración carga `Settings` (`alembic/env.py:25`),
   el validador la para, y `deploy-prod.yml` aborta con los servicios sin
   tocar. Se decide antes del paso a producción; no bloquea nada en staging.

## Estructura

### Documentación (esta feature)

```text
specs/096-logs-limpios/
├── spec.md
├── plan.md              # este fichero
├── research.md          # R1–R16
├── data-model.md        # campos con seudónimo, exentos, zonas, clave
├── quickstart.md        # cómo se valida, en local y en staging
├── contracts/
│   ├── log-record.md    # forma de una línea, error, http.request, seudónimo
│   └── events.md        # los cinco eventos de cierre
├── checklists/requirements.md
└── tasks.md             # lo genera /speckit-tasks
```

### Código

```text
apps/api/
├── Dockerfile                                   # CMD con --no-access-log
├── src/nexus_api/
│   ├── config.py                                # log_pseudonym_key + validador
│   ├── logging.py                               # llama a log_pipeline
│   ├── core/log_pipeline.py                     # NUEVO: cadena, seudónimo, red, zonas
│   ├── core/logging_context.py                  # http.request, tenant_log_scope
│   ├── core/periodic.py                         # NUEVO: run_periodic, each_tenant
│   ├── core/llm_call.py                         # NUEVO: llm_call (zona y llm.call_complete)
│   ├── db/base.py                               # hide_parameters=True
│   ├── api/webhooks/{tiktok,meta_social}.py     # nombres de campo
│   ├── api/admin/{auphere_channels,agent_configs}.py, main.py
│   ├── services/{email,partner_provisioning}.py
│   └── services/{direct_messages,owner_channel_flow,model_lifecycle}.py, api/messages.py
└── tests/
    ├── isolation/_event_sweep.py                # NUEVO: escáner sacado de test_49
    ├── isolation/test_096_*.py                  # NUEVO: las cinco de aislamiento
    ├── isolation/_turn_world.py                 # NUEVO: arnés de turno compartido
    └── unit/test_log_pipeline.py, test_http_request_log.py, test_periodic.py,
        test_config.py, test_tenant_log_scope.py, test_llm_call_complete.py,
        test_096_alarm_inputs.py, test_096_log_call_names.py, test_096_infra_logs.py

apps/worker/
├── Dockerfile                                   # ARG/ENV NEXUS_GIT_SHA
├── src/nexus_worker/
│   ├── logging.py                               # llama a log_pipeline; docstring
│   ├── bootstrap.py                             # las tareas periódicas por run_periodic
│   ├── runtime/{dispatcher,pipeline,llm}.py     # inbound.outcome, herramientas, llm_call
│   ├── streams/{consumer,outbound,owner_fanout,owner_outbox,meta_coexistence,grade_consumer}.py
│   ├── streams/*_cron.py, billing/*_cron.py, signup/*_cron.py
│   ├── jobs/consumer.py, metering/consumer.py
│   └── multimodal/processor.py
└── tests/unit/test_outbound_outcome.py, test_inbound_outcome.py, test_periodic_tasks.py

apps/mcp/tests/test_tool_call_complete.py

apps/mcp/src/nexus_mcp/registry.py               # tool.call_complete + zona sin texto
apps/api/src/nexus_api/services/{evals/judge,test_agent/service,prompt_improver/service}.py, core/litellm_smoke.py

infra/terraform/20-services/{taskdefs,cluster_iam,pgbouncer}.tf
specs/047-la-fabrica-de-agentes/contracts/events.md   # nota en inbound.persisted
docs/logs.md                                     # NUEVO
```

**Decisión de estructura**: todo lo nuevo vive en `nexus_api/core/`, porque lo
usan las dos imágenes (el worker ya importa `nexus_api`, y la API no puede
importar `nexus_worker`).

## Complejidad que la spec no pedía

| Qué | Por qué hace falta | Alternativa más simple descartada |
|---|---|---|
| `run_periodic` y la migración de más de 40 bucles | Es la única forma de que **toda** pasada deje un cierre (7.4, CE-006), con la agrupación (7.5) en un solo sitio | Añadir el evento en cada bucle: más de 40 copias que divergen, como ya divergen hoy los `tick` |
| `hide_parameters=True`, y el resumen de los errores de Postgres en la cadena (enmienda del 2026-12-08) | Sin él, un `INSERT` fallido mete el texto y el número del mensaje en `error.message` (1.7). Y aun con él, Postgres repite la fila en su propio mensaje (`DETAIL`), así que la cadena deja solo el tipo, el `sqlstate` y los nombres | Enmascarar el SQL en la cadena: no ve nombres ni textos |
| Sacar el escáner de `test_49` a un módulo de ayuda | Dos barridos con las mismas reglas y un solo escáner, para que no diverjan | Copiar el escáner en la prueba nueva |
| Cambiar de nombre campos en unas 30 llamadas | El procesador decide por nombre; un nombre que no dice lo que lleva (`detail` con un `mid`, `phone` con el número de Auphere) lo engaña | Detectar por forma: el número del negocio y el del cliente son idénticos |
| `docs/logs.md` | El subsistema no tenía documento, y la regla del repo es leerlo antes de tocarlo | Dejarlo solo en la spec: una spec se congela; el documento sigue vivo |

## Fuera de este plan

- **`call_with_fallback`** (`llm.py:2571`) no tiene llamadores: se deja, con su
  `llm.primary_failed_using_fallback`, para una limpieza aparte.
- **INC-46** (`outbound.dispatcher.sent` se registra antes del commit y se
  repite si el commit falla) es un fallo del despachador, no de sus logs.
  `outbound.outcome` sale en el mismo punto que hoy.
- **La métrica `isolation.log_missing_tenant_tag`** está declarada y nadie la
  incrementa. Con A2 se decide si la sustituye un monitor de Datadog.
