# Tareas: logs limpios

**Entrada**: [spec.md](spec.md) · [plan.md](plan.md) · [research.md](research.md) · [data-model.md](data-model.md) · [contracts/log-record.md](contracts/log-record.md) · [contracts/events.md](contracts/events.md) · [quickstart.md](quickstart.md)

**Pruebas**: test primero (constitución §VII). Cada bloque de pruebas se escribe
y se ve en rojo antes de su implementación. Los tests de logs leen la **salida
renderizada** de la cadena real, nunca `structlog.testing.capture_logs()`
(research R9).

Formato: `[ID] [P?] [Historia] Descripción` · `_Requisitos: N.m_`.
`[P]` = otro fichero y sin dependencias pendientes. Al entregar cada tarea se
anota `Entregado: PR #NNN (rama), fusionado YYYY-MM-DD`.

Comandos (desde la raíz del worktree; `--directory` cambia de carpeta, de ahí
las rutas absolutas):

```bash
./scripts/verify.sh lint
uv run --directory apps/api pytest "$PWD/apps/api/tests/isolation" -q
uv run --directory apps/api pytest "$PWD/apps/api/tests/unit" -q
uv run --directory apps/api pytest "$PWD/apps/worker/tests" -q
uv run --directory apps/api pytest "$PWD/apps/mcp/tests" -q
```

---

## Fase 1 — Preparación

**Propósito**: lo que hay que saber o tener antes de tocar código.

- [X] T001 **Luis** crea los dos secretos, en texto plano, con un valor que se genera en su máquina y no se imprime:

  ```bash
  aws secretsmanager create-secret --name nexus/staging/log-pseudonym --secret-string "$(openssl rand -hex 32)" --profile nexus --region eu-south-2
  ```
  ```bash
  aws secretsmanager create-secret --name nexus/prod/log-pseudonym --secret-string "$(openssl rand -hex 32)" --profile nexus --region eu-south-2
  ```

  El agente lo comprueba solo con `aws secretsmanager describe-secret --secret-id nexus/<ws>/log-pseudonym` (nunca `get-secret-value`). Sin el de staging, el `plan` de T014 falla. _Requisitos: 1.6_

  Hecho: los dos existen desde el 2026-12-07 (23:03 y 23:04, hora de Madrid), comprobado con `describe-secret`.
- [X] T002 [P] Inventario de las tareas del `scheduler`, como sección «Inventario» al final de R15 en `specs/096-logs-limpios/research.md`. Una fila por nombre de `SCHEDULER_TASK_NAMES` (`apps/worker/src/nexus_worker/bootstrap.py:177`) con:
  - si es periódica o no (`heartbeat` y `grade-consumer`, por ejemplo, no lo son);
  - intervalo, y si es fijo o se calcula en cada vuelta;
  - si la primera pasada va al arrancar o tras la primera espera;
  - si recorre negocios y cómo (`wallet_crons._loop`, `run_for_reservation_tenants`, bucle propio);
  - qué evento de cierre o de detalle escribe hoy.

  Las que no encajan en `run_periodic(name, every, stop, pass_fn)` se nombran, y se decide ahí qué parámetro hace falta (por ejemplo `first_run="now"|"after"` o `every` como función). Se marca dónde salen hoy `ops.meta_reconciliation` (`meta_reconciliation_cron.py:182`), `platform_alert` (`platform_watcher.py:366`) y `leader.term_failed` (`core/leader.py:105`). _Requisitos: 7.4, 7.5, 9.1_
- [X] T003 [P] Prueba guarda de las alarmas, `apps/api/tests/unit/test_096_alarm_inputs.py`, **en verde hoy y en verde siempre**. Un barrido por AST de `apps/{api,worker,channels,mcp}/src` comprueba que `ops.meta_reconciliation`, `platform_alert` y `leader.term_failed` siguen saliendo como nombre literal de evento. Nada más: la parte del texto de asyncpg va en T005. _Requisitos: 9.1_
- [X] T004 [P] Barrido de las 49 pruebas que usan `capture_logs` (`grep -rl capture_logs apps/*/tests`). Lista, al pie de esta tarea, las que comprueban:
  - un argumento que esta spec convierte: `error` como texto, `error_type`, `reason`, `detail`, `why`, `to_masked`, `normalised`, `from_phone`, `phone`, `account`, `version`, `message_id` o `conversation_id` de TikTok;
  - un evento que se sustituye (contrato `events.md`).

  `capture_logs` ve los argumentos en bruto, así que tras `error=exc` un `entry["error"] == "boom"` se rompe. La lista la usan T010, T024, T026, T027, T036 y las tareas de la Fase 7. _Requisitos: 9.2_

  Hallazgos (2026-12-07). De las 49, dos no comprueban nada capturado (`test_tokens_stay_out_of_request_logs.py`, `test_billing_logs_carry_no_card.py`). Afectadas, 11 ficheros y 13 funciones:

  - **Seguro.**
    - `integration/builder/test_063_draft_failure_is_named.py:44-45`: `why == "bad_json"` y `detail[...]` de `jobs.agent_draft.unavailable` (`agent_draft.py:171, 175`). `BuilderUnavailable` es de control de flujo: se trata como `Skip` (`why=exc.code`). **T027.**
    - `integration/test_direct_message_log_trail.py:182-183`: el teléfono no está en ninguna entrada. Con `recipient=<crudo>` se lee la salida renderizada. **T024.**
    - `isolation/test_78_otp_code_never_logged.py:143`: `outbound.dispatcher.blocked_membership`. **T045.**
    - `integration/reservas/test_la_agenda_llega_a_google.py:663`: `error_type`. **T036.**
    - `worker/tests/unit/test_057_agenda_not_ready.py:435`: `error == "ConnectionRefusedError"`. **T036.**
    - `worker/tests/unit/test_classifier_reaches_the_provider.py:425`: `raw`. **T025.**
    - `unit/test_email_send_template.py:269`: `body`. **T025.**
  - **Según la implementación.**
    - `integration/reservas/test_templates_auto.py:252-253`: `error_type` y `code` salen de `**_meta_error(exc)` (`templates.py:279`). **T036** cambia `_meta_error`.
    - `mcp/tests/test_amigable_cobro_trace_unit.py:213, 228, 253`: `error`/`network_error` con el nombre del tipo, por `**fields` (`amigable_cobro/tools.py:548`). Se escribe dentro de la zona: **T036** lo pasa a `error_kind`.
    - `integration/reservations/test_auto_pass.py:597`: `error=describe_error(exc)` (`auto_pass.py:383`). **T026** lo pasa a `error=exc`.
    - `worker/tests/unit/test_simulation_failures.py:82`: `detail` es texto de excepción guardado antes (`simulation/failures.py:85, 95`), el riesgo aceptado de `data-model.md` §5. Se deja.
  - **A vigilar** (pasan por código que cambia, no leen lo que cambia): `test_admin_owner_invitation.py:617, 645-660`, `test_response_model_is_served.py:81-84`, `test_dlq_tool.py:346`, `test_cache_write_lane.py:292`, y las que llaman a funciones de crons (`test_la_agenda_llega_a_google.py:443, 558, 727`, `test_templates_auto.py:21`, `test_worker_crons.py:18-19, 664`).
  - **Ninguna** lee `version` (la única era `test_meta_graph_version.py:103`, que no usa `capture_logs` y ya está adaptada en T010), `pipeline.skipped.*`, `inbound.persisted`, `tool.*`, `llm.all_attempts_exhausted` ni los cierres de cron.

**Checkpoint**: secretos creados, inventario escrito, guarda de alarmas en verde.

---

## Fase 2 — Fundacional: la cadena común

**Propósito**: la cadena de `log_pipeline.py` con todos sus pasos menos el
seudónimo, las zonas sin texto y la infraestructura de staging. Bloquea todas
las historias: el seudónimo (US1) y el objeto `error` (US4) viven en ella.

### Pruebas (en rojo antes de implementar)

- [X] T005 `apps/api/tests/unit/test_log_pipeline.py`, contra la salida renderizada (ayudante `capture_rendered()` de T008):
  - campos de toda línea (`log-record.md` §1); `version` desde `NEXUS_GIT_SHA` y `unknown` sin ella;
  - el objeto `error` (§2): con `exc_info`; con `error=exc` (sin `stack`); con `error_kind=`; con `error="texto"`; con `error_code=`; sin excepción, `stack` vacío; ninguna línea con `exception`;
  - zona sin texto: `message` vacío y `stack` solo con marcos y tipos, también los de `__cause__` y `__context__`;
  - fuera de la zona: una excepción marcada al salir de ella, **o una que la encadene**, sale igual de vacía; también una que no admite atributos nuevos (una excepción hecha con `@dataclass(frozen=True)`, que rechaza `setattr`);
  - `coerce_values`: UUID, modelo de Pydantic y excepción pasan a texto; `Decimal` pasa a `float`, sin comillas;
  - una línea de `logging` estándar con `extra={…}` sale con los mismos campos más `logger`;
  - el texto `password authentication failed` de una `asyncpg.InvalidPasswordError` registrada con `error=exc` sigue en la línea (R8).

  _Requisitos: 4.1, 4.2, 4.4, 5.1, 5.2, 9.1_
- [X] T006 [P] `apps/api/tests/unit/test_096_log_call_names.py`: barrido por AST de las llamadas de log; falla si alguna pasa `version`, `http` o `logger` como argumento (R10). En rojo hoy por las 5 de `version=`. _Requisitos: 5.1_
- [X] T007 [P] `apps/api/tests/unit/test_096_infra_logs.py`, lectura estática de los ficheros:
  - `apps/worker/Dockerfile` y `apps/api/Dockerfile` declaran `ARG NEXUS_GIT_SHA` y `ENV NEXUS_GIT_SHA` en la etapa final;
  - `infra/terraform/20-services/taskdefs.tf`: `local.secrets` lleva `NEXUS_LOG_PSEUDONYM_KEY` con `valueFrom` del `data "aws_secretsmanager_secret" "log_pseudonym"`, sin clave JSON detrás;
  - `cluster_iam.tf`: su ARN en `execution_secrets`;
  - `pgbouncer.tf`: `LOG_CONNECTIONS`, `LOG_DISCONNECTIONS` y `LOG_STATS` a `"0"`, y nada que apague `LOG_POOLER_ERRORS`.

  _Requisitos: 1.6, 5.1, 6.1, 6.2, 6.3_

### Implementación

- [X] T008 `apps/api/src/nexus_api/core/log_pipeline.py`, nuevo. `configure(service: str, *, dev: bool)` monta la cadena de `plan.md` §1:
  - `merge_contextvars`, `add_log_level`, `TimeStamper(fmt="iso", utc=True)`, `add_version`, `error_fields` (sustituye a `format_exc_info`), `coerce_values`; deja en su sitio, todavía sin efecto, los pasos `pseudonymize` y `mask_identifiers` que llena T023;
  - JSON, o consola con `dev`;
  - un `ProcessorFormatter` en el manejador raíz, con `foreign_pre_chain` = los mismos pasos más `ExtraAdder`;
  - la zona: variable de contexto `no_text_zone` y el gestor `no_text_zone()`. Al salir con una excepción, la marca (`exc._nexus_no_text = True`); si la excepción no admite atributos nuevos, la recuerda de otra forma que `error_fields` también consulte (un `weakref.WeakSet`, o un registro por `id` acotado si tampoco admite referencias débiles); el caso de T005 decide cuál. `error_fields` trata como sin texto toda la cadena (`__cause__`, `__context__`) si cualquier eslabón lleva la marca;
  - `capture_rendered()`, para las pruebas: monta la cadena real con un búfer y devuelve las líneas como diccionarios. Restaura **exactamente** la configuración anterior de structlog al salir (el porqué está en el docstring del fixture de `test_6_logs_carry_tenant_id.py`).

  T005 en verde salvo lo que dependa de T009. _Requisitos: 4.1, 4.2, 4.4, 5.1, 5.2_
- [X] T009 `apps/api/src/nexus_api/logging.py` y `apps/worker/src/nexus_worker/logging.py` llaman a `log_pipeline.configure()`. La API conserva `RedactAccessLog`. El docstring del worker pasa a decir lo que hace: no liga nada por sí mismo; el negocio lo fija `tenant_log_scope` (T030). T005 en verde. _Requisitos: 4.1, 5.1_
- [X] T010 Las 5 llamadas con `version=` (research R10): `apps/api/src/nexus_api/main.py:89` → `app_version=`; `services/partner_provisioning.py:152` y `api/admin/agent_configs.py:1123, 1137` → `config_version=`; `apps/worker/src/nexus_worker/streams/whatsapp_health_cron.py:149` → `graph_version=`. Adaptar las pruebas de T004 que lean `version`. T006 en verde. _Requisitos: 5.1_
- [X] T011 Las tres zonas sin texto (`data-model.md` §3):
  - `apps/mcp/src/nexus_mcp/registry.py`: `MCPRegistry.dispatch` abre `no_text_zone()` alrededor de la validación de argumentos y la ejecución (el paquete ya depende de `nexus-api`);
  - `apps/worker/src/nexus_worker/runtime/pipeline.py`: `_dispatch_memory_tool`, igual;
  - `apps/api/src/nexus_api/core/llm_call.py`, nuevo: el gestor `llm_call(...)`, que de momento mide y abre la zona. Lo usan `LLMRouter._call_with_resilience` y `LLMRouter._routed`, y `LiteLLMProvider.astream_complete` y `astream_with_tools` (`apps/worker/src/nexus_worker/runtime/llm.py:1808, 1894`, que solo llama Companion en `runtime/companion/graph.py`; los de `InMemoryProvider` y el `Protocol` no se tocan), y las cinco llamadas directas a LiteLLM: `apps/worker/src/nexus_worker/multimodal/processor.py`, `apps/api/src/nexus_api/services/evals/judge.py`, `services/test_agent/service.py`, `services/prompt_improver/service.py` y `core/litellm_smoke.py`. T047 le añade el evento.

  Va en `nexus_api` porque cuatro de esas llamadas viven en la API, que no puede importar `nexus_worker`. _Requisitos: 1.7, 4.4_
- [X] T012 [P] `apps/api/src/nexus_api/db/base.py`: `hide_parameters=True` en los tres `create_async_engine`. _Requisitos: 1.7, 4.3_
  - **Enmienda del 2026-12-08: no basta.** Postgres repite la fila en su propio mensaje (`DETAIL`, o la primera línea de un `CAST`), y asyncpg cita el argumento que no puede codificar. `error_fields` y `coerce_values` resumen ahora un error de Postgres de esas clases (`_database_summary`, contrato §2). Las clases 08, 28, 40, 53, 57 y 58 conservan su texto. Casos en `test_log_pipeline.py` y quinto caso de T018.
- [X] T013 Infraestructura, en `infra/terraform/20-services/`:
  - `data "aws_secretsmanager_secret" "log_pseudonym"` con `name = "nexus/${terraform.workspace}/log-pseudonym"`;
  - en `taskdefs.tf`, `{ name = "NEXUS_LOG_PSEUDONYM_KEY", valueFrom = data.aws_secretsmanager_secret.log_pseudonym.arn }` dentro de `local.secrets` (llega a las cinco tareas y a la de migración);
  - en `cluster_iam.tf`, su ARN en los `resources` de `execution_secrets`;
  - en `pgbouncer.tf`, `LOG_CONNECTIONS=0`, `LOG_DISCONNECTIONS=0` y `LOG_STATS=0`.

  Y `ARG NEXUS_GIT_SHA=unknown` / `ENV NEXUS_GIT_SHA=$NEXUS_GIT_SHA` en la etapa final de `apps/worker/Dockerfile`. `terraform fmt` y `terraform validate`. T007 en verde. _Requisitos: 1.6, 5.1, 5.2, 6.1, 6.2, 6.3_
- [X] T014 `apply` en **staging**, antes de fusionar nada de esta spec en `develop` (necesita T001). Siempre con `-target`, nunca entero: un `apply` sin acotar de este stack ya revirtió cosas en staging (memorias `alarmas-plataforma-antes-de-051` y `partner-staging-sin-clave-proxy`). En `bash`, con un array (en zsh los flags de una variable no se parten):
  - Comprobado a las 23:27 UTC: los seis servicios en `COMPLETED` con sus revisiones nuevas (api :22, runner :21, scheduler :19, egress :19, metering :14, pgbouncer :5). La imagen sigue siendo la de develop: la cadena nueva llega al fusionar.

  ```bash
  cd infra/terraform/20-services && terraform workspace select staging
  T=(-target=aws_ecs_task_definition.service -target=aws_ecs_service.service \
     -target=aws_ecs_task_definition.migrate \
     -target=aws_ecs_task_definition.pgbouncer -target=aws_ecs_service.pgbouncer \
     -target=aws_iam_role_policy.execution_secrets \
     -target=aws_iam_role_policy.execution_proxy_secrets)
  terraform plan -var-file=staging.tfvars "${T[@]}" -out=.terraform/096-staging.tfplan
  ```

  En un worktree sin `.terraform`, `terraform init -backend-config=<raíz del repo>/infra/terraform/backend.hcl -plugin-dir=<raíz del repo>/infra/terraform/20-services/.terraform/providers` evita volver a bajar el proveedor.

  **Se lee el diff y solo pueden aparecer**:
  - en las definiciones de tarea, el `valueFrom` de `NEXUS_LOG_PSEUDONYM_KEY` (y las revisiones nuevas que eso crea);
  - en los servicios, el cambio a esas revisiones;
  - las tres variables de pgbouncer;
  - el ARN en los dos permisos (`execution_secrets` y, en staging, `execution_proxy_secrets`: la API y el runner de staging arrancan con ese otro rol).

  Cualquier otra cosa (por ejemplo `LITELLM_PROXY_API_BASE` o `NEXUS_LLM_PROXY_REQUIRED`, si `develop` aún trae el proxy para staging) para la tarea y se pregunta a Luis. Después, `terraform apply .terraform/096-staging.tfplan`.

  Comprobación: el despliegue lanza la migración por familia (`ssm_deploy.tf:8`), así que coge sola la revisión nueva. Que cada servicio y la migración la lleven:

  ```bash
  for td in $(aws ecs describe-services --cluster "$(aws ssm get-parameter --name /nexus/staging/deploy/cluster --query Parameter.Value --output text --profile nexus --region eu-south-2)" --services nexus-staging-api nexus-staging-runner nexus-staging-scheduler nexus-staging-egress nexus-staging-metering --query 'services[].taskDefinition' --output text --profile nexus --region eu-south-2) $(terraform output -raw migrate_task_definition_family); do
    aws ecs describe-task-definition --task-definition "$td" --query 'taskDefinition.containerDefinitions[].secrets[?name==`NEXUS_LOG_PSEUDONYM_KEY`].name' --output text --profile nexus --region eu-south-2
  done
  ```

  Hecho el 2026-12-07. Primer `apply` a las 22:52 UTC. La API y el runner no arrancaron sus tareas nuevas: `AccessDeniedException` del rol `nexus-staging-ecs-execution-proxy`, porque faltaba el ARN en `execution_proxy_secrets`. Las tareas viejas siguieron sirviendo, sin caída. Arreglado con un segundo `apply` de ese recurso solo, a las 23:10 UTC. La prueba de T007 cubre ya las dos políticas.

  Las tareas arrancan con la imagen de siempre y una variable que aún nadie lee. **La Fase 2 se fusiona en `develop` justo después**, antes de cualquier historia: si no, un `apply` desde `develop` quitaría la variable y, con la Historia 1 dentro, staging no arrancaría. **Nada en prod**: el paso de prod es T063. _Requisitos: 1.6, 6.1, 6.2, 6.3_

**Checkpoint**: T005–T007 en verde; `test_6`, `test_49`, `test_076_*`, `test_78`, `test_tokens_stay_out_of_request_logs` y `test_billing_logs_carry_no_card` siguen en verde; `./scripts/verify.sh lint`.

---

## Fase 2b — Las puertas de la constitución

- [X] T015 `apps/api/tests/isolation/_event_sweep.py`, nuevo: el escáner de `test_49_new_events_carry_tenant_and_agent.py` (`Emission`, `scan_source`, `sweep`, `violations`) pasa aquí **sin cambiar ninguna aserción** de `test_49`, que lo importa y sigue en verde. Lo usa T043. _Requisitos: 7.7_
- [X] T016 Arnés de turno compartido, `apps/api/tests/isolation/_turn_world.py`: procesa turnos de prueba por el consumidor y el despachador reales (`handle_entry`, `run_turn`), con el proveedor del canal y el modelo simulados, dos negocios, y WhatsApp (teléfono y BSUID), Instagram y Messenger. Partir de `apps/worker/tests/unit/_router_world.py` o del de `test_consumer_trace.py`. Devuelve las líneas renderizadas con `capture_rendered()`, también las de `logging` estándar. Lo usan T017, T018 y T028: va antes que ellas, para que no se escriba tres veces. _Requisitos: 8.1, 8.2, 8.3_
  - **Hecho el 2026-12-08.** Por defecto va por el camino de producción: ventana de 3000 ms (`runner_coalesce_window_ms`, sin sobrescribir en Terraform), así que `handle_entry` guarda y programa, y cada turno corre por `execute_due_turn` de uno en uno. Con `window_ms=0`, el turno corre dentro de `handle_entry` y, con `slots=1`, todas las entradas pasan por el mismo `_slot_worker`.
  - El modelo: `LiteLLMProvider` de verdad con `_proxied_acompletion` simulado. El envío: `_drain_tenant` de verdad con un adaptador que apunta.
  - Cada unidad de trabajo (`entry`, `turn`, `deliver`) deja su tramo de salida (`Turns.segments`), para atribuir líneas a un negocio (T028).
  - Control positivo, `test_096_turn_world.py`: los dos negocios, cinco tipos de persona, con y sin ventana; todas se guardan, pasan por el modelo y reciben un envío. Con el código de hoy salen en claro el identificador y el `thread_id` en `pipeline.run.start`, y el `wamid` en `outbound.dispatcher.sent`.
- **Aislamiento (§I).** Garantía 6 y privacidad del cliente final. Cada prueba es la primera tarea de su historia, para que cada historia se pueda fusionar sola. Un rojo bloquea la fusión:
  - T017 `test_096_logs_carry_no_customer_id.py` (8.1), US1;
  - T018 `test_096_logs_carry_no_message_text.py` (8.3), US1;
  - T019 `test_096_log_calls_pass_no_exception_text.py` (1.7, 4.4), US1;
  - T028 `test_096_turn_logs_carry_their_tenant.py` (8.2), US2;
  - T043 `test_096_closing_events.py` (7.7), US5.
- **Licencias (§VIII).** No aplica: ninguna dependencia nueva (research R16).
- **Medidor.** No aplica: no gasta modelo, reloj de máquina ni herramientas de pago.

**Checkpoint**: `test_49` en verde con el escáner fuera; el arnés de T016 procesa un turno de cada canal.

---

## Fase 3 — Historia 1: ningún log lleva el identificador ni las palabras del cliente final (P1) 🎯 MVP

**Objetivo**: seudónimo por campo y red sobre todo texto; ningún texto de
mensajes, respuestas ni herramientas.

**Prueba independiente**: un turno de WhatsApp de prueba; ningún log lleva el
número ni el texto, y los que identifican a la persona llevan el mismo
seudónimo.

### Pruebas (en rojo antes de implementar)

- [X] T017 [P] [US1] `apps/api/tests/isolation/test_096_logs_carry_no_customer_id.py`. Con el arnés de T016, turnos de WhatsApp (teléfono y BSUID), Instagram y Messenger. Sobre todas las líneas renderizadas, también las de `logging` estándar:
  - ningún identificador en claro: entero, sin `+`, ni sus últimos 8 dígitos;
  - ningún `wamid.` en claro;
  - el mismo seudónimo en todas las líneas de la persona y en dos turnos suyos (escenario 1.2);
  - seudónimos distintos para dos personas del mismo negocio (escenario 1.3);
  - `thread_id` con el segmento `:user:` sustituido.

  _Requisitos: 1.1, 1.2, 1.3, 1.5, 1.8, 8.1, 8.4_
- [X] T018 [P] [US1] `apps/api/tests/isolation/test_096_logs_carry_no_message_text.py`. Con el arnés de T016, un turno con un texto centinela único en el mensaje entrante, en la respuesta del agente y en los argumentos de una herramienta. La herramienta falla con una excepción cuyo mensaje lleva el centinela; el modelo también; y una escritura en base falla con él en los parámetros. El centinela no puede aparecer en ninguna línea, tampoco en las de fuera que registran el fallo: `handler.llm_failed`, `schedule_turn.tool_failed`, `turn.failed`, `consumer.turn_failed` y `jobs.handler_failed`. _Requisitos: 1.7, 4.3, 4.4, 8.3, 8.4_
  - **Escrita el 2026-12-08, en rojo a propósito.** Cuatro casos por el camino con ventana. El texto entrante y la respuesta, y la escritura que falla (`provider_message_id` de más de 512 con el centinela), ya salen limpios. Filtran `tool.error` (herramienta que falla) y `handler.llm_failed` (modelo que falla): las dos registran `error=str(exc)` fuera de la zona. Se ponen en verde con T026/T027; entonces se marca.
  - **En verde el 2026-12-08** con T026 y T027, sin tocar la prueba.
  - Quinto caso, por la enmienda de T012: con el motor de la aplicación y el driver de verdad, una restricción única (23505), un `CAST` en el servidor (22P02) y un argumento que asyncpg no codifica (22000). Primero comprueba que el centinela está en `str(exc)`, y después que no sale en ninguna línea.
  - `schedule_turn.tool_failed` y `jobs.handler_failed` no salen de un turno de canal: los cubre el barrido de T019.
- [X] T019 [P] [US1] `apps/api/tests/isolation/test_096_log_calls_pass_no_exception_text.py`. Barrido por AST de `apps/{api,worker,channels,mcp}/src`, donde `e` es un nombre ligado en un `except`. Falla si el valor de un argumento de una llamada de log contiene, **en cualquier punto de su expresión**:
  - `str(e)`, `repr(e)` o un f-string con `e`, también recortados o dentro de otra llamada (`str(exc)[:200]`);
  - una lectura de un atributo de texto de `e`: `message`, `args`, `reason`, `detail`, `text`, `body`, `response`, `__cause__` y `__context__`.

  **Sin lista de excepciones.** En rojo hoy por 273 llamadas con el texto y 21 que leen esos atributos (barrido del 2026-12-07). _Requisitos: 1.7, 4.4_
  - **Hecho el 2026-12-08.** En rojo al escribirla con 294 argumentos en 291 llamadas (api 125, worker 156, channels 10, mcp 3), todos con nombre y todos de loggers; en verde tras T026 y T027.
  - Ampliada al implementar: también mira las funciones que reciben la excepción en un parámetro con tipo anotado (`exc: TikTokAPIError`). Ese hueco escondía `tiktok_bm/adapter.py::_log_failure` (`detail=exc.message`), el único caso. El control positivo lo cubre.
  - Y `getattr(e, "message", "")` con un atributo de texto: escondía `meta_message=` en `outbound.dispatcher.meta_social_refused` (`streams/outbound.py`), que pasa a `error=exc`. También en el control positivo.
  - Y los alias dentro del mismo cuerpo, también en varios pasos (`error_str = f"…{exc}"`, `msg.last_error = error_str` y después `error=msg.last_error`) y `**motivo` con el texto en un valor. Encontró ocho (todas vistas también contra `HEAD`):
    - cinco en `outbound.py` (`unsupported_capability`, `permanent_failure_no_retry`, `permanent_failure`, `retry` y `media_storage_failed`);
    - `owner_outbox.permanent_failure`;
    - `reminder_cron.dispatch_failed`, que además se saltaba la zona sin texto de `registry.dispatch`.
    - `channel.unlink.step_failed` (`**motivo`).

    Todas pasan a `error=exc`; lo guardado en la base no cambia.
  - Lo que no ve: `log.x("… %s", exc)` con el texto en el formato, un texto que cruza de una función a otra, y un diccionario armado aparte (`**_meta_error(exc)`, que es de T036).
- [X] T020 [P] [US1] Casos del seudónimo en `apps/api/tests/unit/test_log_pipeline.py` (`log-record.md` §4):
  - formato `p_` + 16 hex; misma entrada, mismo valor; el teléfono se normaliza a dígitos;
  - BSUID, identificadores de Instagram, Messenger y TikTok, y `wamid`, tal cual;
  - cada campo de `data-model.md` §1, también dentro de listas;
  - `thread_id` en su campo y dentro de un texto;
  - la red: 8 a 20 dígitos, con `+` o prefijo `ES.` delante; nada si van pegados a letra, dígito, `-` o `_`;
  - el mismo BSUID en un campo y dentro de un texto da el mismo seudónimo (se calcula sobre el BSUID entero);
  - un teléfono dentro de `error.message` y dentro de `error.stack` también se sustituye;
  - `wamid.` + base64 dentro de un texto;
  - los campos exentos de §2 y los valores numéricos no cambian;
  - la clave no aparece nunca en la salida;
  - las listas `PSEUDONYM_FIELDS` y `EXEMPT_FIELDS` del código son las de las tablas de `data-model.md` (se leen del fichero).

  _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5, 1.8, 4.3_
- [X] T021 [P] [US1] `apps/api/tests/unit/test_config.py`:
  - `NEXUS_LOG_PSEUDONYM_KEY` entra en `_set_prod_secrets`;
  - con `NEXUS_ENVIRONMENT` en `staging`, `production` o `prod`, sin clave o con la de desarrollo, `Settings()` falla y el error nombra `NEXUS_LOG_PSEUDONYM_KEY`;
  - con `dev` y con `ci` arranca con la de desarrollo.

  Y todas las pruebas que construyen `Settings()` con `NEXUS_ENVIRONMENT` en `staging`, `production` o `prod` reciben la clave. Las de producción la cogen de `_set_prod_secrets`; las de staging no lo llaman (por ejemplo `test_email_delivery_mode.py`, líneas 49, 57 y 77). Se buscan con `grep -rn 'NEXUS_ENVIRONMENT", "\(staging\|production\|prod\)"' apps/*/tests` y se les pone la clave. _Requisitos: 1.6_

### Implementación

- [X] T022 [US1] `apps/api/src/nexus_api/config.py`: campo `log_pseudonym_key` con un valor fijo de desarrollo, y un validador que falla el arranque en `{"staging", "production", "prod"}` sin clave o con la de desarrollo. No usa `is_dev` ni `is_prod` (research R3). T021 en verde. _Requisitos: 1.6_
- [X] T023 [US1] En `log_pipeline.py`, los pasos `pseudonymize` y `mask_identifiers`:
  - HMAC-SHA256 con la clave de `Settings`, leída una vez en `configure()`;
  - `PSEUDONYM_FIELDS` y `EXEMPT_FIELDS` copiadas literalmente de `data-model.md` §1 y §2;
  - la regla de `thread_id`, la red de dígitos y la de `wamid` (`log-record.md` §4).

  T020 en verde. _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5, 1.8_
  - **Hecho el 2026-12-08.** `pseudonym()` es pública (la usan T017 y T020). `configure()` y `capture_rendered()` aceptan `pseudonym_key` (sin ella, la de `Settings`). Los exentos se miran por nombre arriba del todo y por ruta dentro (`error.code`); un campo de la lista de seudónimo también se sustituye dentro de un diccionario anidado. `event` ya no es exento (enmienda en `data-model.md` §2).
  - T022: el validador va detrás de `_forbid_dev_secrets_in_prod`, y en producción la clave entra además en su lista de culpables, para que el error las nombre todas.
- [X] T024 [US1] Las llamadas de la tabla «Llamadas que hay que cambiar en origen» de `data-model.md` §1:
  - `direct_messages.py` (8) y `api/messages.py:56` → `recipient=<crudo>`;
  - `owner_channel_flow.py` (7) → `phone=<crudo>`, y `:180` → `owner_phone=`;
  - `webhooks/tiktok.py:174, 187, 209, 233, 271` → `provider_message_id=`, y `:129` → `provider_conversation_id=`;
  - `webhooks/meta_social.py:107` → `provider_message_id=`;
  - `cobranza_reminder_cron.py:603` → `external_customer_id=`;
  - `admin/auphere_channels.py:249, 389` → `channel_phone=`;
  - `model_lifecycle.py:483` → `to_model=`.

  `_mask_phone` y `mask_phone` dejan de usarse en logs. `mask_phone` sigue en la respuesta de `admin/send_only.py`. Adaptar las pruebas de T004 que lean esos campos. _Requisitos: 1.1, 1.5_
  - **Hecho el 2026-12-08.** `_mask_phone` se borra; `mask_phone` queda solo en `admin/send_only.py`. `test_direct_message_log_trail.py` lee la salida renderizada (`capture_rendered`) e incluye un envío rechazado.
- [X] T025 [US1] Los dos campos de texto libre que nombra el Contexto de la spec (`data-model.md` §1): `apps/worker/src/nexus_worker/runtime/pipeline.py:1596` (`raw=`, la respuesta cruda del clasificador) pasa a `raw_length=`; `apps/api/src/nexus_api/services/email.py:175` (`body=`, el cuerpo de error del proveedor de correo) se queda con `status=` y, si viene, `error_code=`. Adaptar sus pruebas. _Requisitos: 1.7_
  - **Hecho el 2026-12-08.** `error_code=` es el `name` de Resend (`validation_error`…); `_without_links` se borra porque el cuerpo ya no se registra.
- [X] T026 [US1] Conversión del texto de excepción a `error=exc` en `apps/api/src` (barrido de R5: `str(e)`, `repr(e)` o un f-string como valor de `error`, `reason`, `detail`, `why` o `missing`). Si la llamada ya lleva `error=`, el otro argumento desaparece. Las lecturas de atributos de texto (`exc.message`, `exc.reason`…) pasan también a `error=exc`; las de códigos (`exc.code`, `exc.status_code`) se quedan, como `error_code=`. Una excepción de control de flujo con mensaje propio, como `Skip` en `billing/process_event.py` (`reason=str(skip)`), no pasa a `error=`: se le da un atributo con un código fijo (`skip.code`, por ejemplo `already_credited`) y se registra ese. Adaptar las pruebas de T004 afectadas. _Requisitos: 1.7, 4.3, 4.4_
  - **Hecho el 2026-12-08.** 103 con un codemod por posiciones del AST (`error=str(exc)`, también recortado, pasa a `error=exc`; el recorte se pierde: `error.message` no se trunca) y 22 a mano. `reason=`/`why=` con el texto, y `reason=exc.message` de `MetaAPIError` y `TikTokAPIError`, pasan a `error=exc` (su `str()` ya incluye el mensaje). Las 14 llamadas que quedan con `error=exc` y `code=exc.code` (Meta y TikTok, en api y channels) pasan a `error_code=exc.code`: el código del proveedor va dentro de `error.code` (contrato §2).
  - Códigos fijos, añadidos sin renombrar lo que había: `MalformedResponseError.code` (`missing_block`, `empty_block`), `_Failure.code` del renderer (su motivo ya era un código), `BuilderUnavailable.why` y `BuilderUnavailable.log_fields()` (motivo, tipo de la causa y el `detail` de 063), y `ChannelResolutionError.code`.
  - `auto_pass.py`: `describe_error` se borra; `reservations.auto_pass_failed` lleva `error=exc, exc_info=True`, y la traza conserva el error de debajo. Con `hide_parameters` (T012), los parámetros de SQL ya no salen.
- [X] T027 [US1] Lo mismo en `apps/worker/src`, `apps/mcp/src` y `apps/channels/src`. Después de T026, nunca a la vez: comparten pruebas. T019 en verde. _Requisitos: 1.7, 4.3, 4.4_
  - **Hecho el 2026-12-08.** 146 con el codemod (worker 143, mcp 3) y 23 a mano. `Skip` lleva `code` (`unknown_tier`, `not_a_credit_purchase`, `payment_pending`, `already_credited`, `non_positive_amount`) y `metering.billing_event_skipped` registra `reason=skip.code`. `jobs.agent_draft.unavailable` usa `**exc.log_fields()`. `ops.dlq.failed` deja `safe_cause` y pasa a `error=exc`: los identificadores los cambia la cadena.
  - Pruebas: las que nombran un evento convertido y las que leen `error`, `reason`, `detail` o `why` de una línea capturada (api, worker, mcp y channels), todas en verde sin cambios salvo `test_auto_pass.py`.

**Checkpoint**: T017–T021 en verde. Las pruebas de aislamiento existentes de la Fase 2 siguen en verde. `./scripts/verify.sh lint` y las suites de la API y del worker. La historia se puede fusionar sola, con T014 hecho antes.

---

## Fase 4 — Historia 2: todo log de un turno dice de qué negocio es (P1)

**Objetivo**: `tenant_id` y `channel_id` en el contexto en cada sitio donde
empieza el trabajo de un negocio, y nunca de un negocio a otro.

**Prueba independiente**: turnos intercalados de dos negocios en el mismo
proceso; cada línea lleva el negocio de su turno.

### Pruebas (en rojo antes de implementar)

- [X] T028 [P] [US2] `apps/api/tests/isolation/test_096_turn_logs_carry_their_tenant.py`, con el arnés de T016:
  - turnos intercalados de los negocios A y B por el mismo `_slot_worker` del consumidor: toda línea emitida durante un turno lleva su `tenant_id` y su `channel_id` (aunque quien escribe no los pase), y ninguna el del otro;
  - tras el turno de A, la primera línea del de B no lleva nada de A;
  - **barrido de 2.3**: la lista de consumidores sale de las tareas que arranca `apps/worker/src/nexus_worker/bootstrap.py`, no se escribe a mano. Para cada consumidor con entradas de un negocio (`jobs/consumer.py`, `owner_fanout`, coexistencia, `grade_consumer`, `owner_outbox`, medición…), una entrada de prueba de un negocio: todas sus líneas llevan su `tenant_id`. Los que trabajan por partner o por stream entero (el consumidor de facturación, el reclamador) se excluyen por nombre, con la razón de research R14. Uno nuevo que no esté en ninguna de las dos listas pone la prueba en rojo.

  _Requisitos: 2.1, 2.2, 2.3, 8.2, 8.4_

  **Hecho (2026-12-08).** Como casi todas las líneas ya pasan `tenant_id` a mano, la prueba sondea con líneas que no lo pasan (una de structlog y otra de `logging`): en la llamada al modelo y en cada envío (negocio y canal exactos de la entrada), y en cada apertura de `tenant_scoped_session` (el negocio de los logs es el de la base). Once casos de consumidor; el barrido clasifica todo `_spawn` de `bootstrap.py`, y las periódicas, derivadas de `SCHEDULER_TASK_NAMES`, quedan para T042.
- [X] T029 [P] [US2] `apps/api/tests/unit/test_tenant_log_scope.py`:
  - restaura lo anterior al salir, también con una excepción y anidado;
  - una tarea creada con `asyncio.create_task` dentro lo hereda, y lo que fija la tarea no vuelve al padre;
  - barrido: ninguna llamada a `bind_contextvars` en `apps/worker/src`.

  _Requisitos: 2.1, 2.2_

  **Hecho.** El barrido mira por `ast`, y también `bind_tenant`, `clear_contextvars` y `unbind_contextvars`. Sin canal (o sin negocio), el ámbito oculta el de fuera.

### Implementación

- [X] T030 [US2] `tenant_log_scope(tenant_id, channel_id=None)` en `apps/api/src/nexus_api/core/logging_context.py`, junto a `bind_tenant`, sobre `structlog.contextvars.bound_contextvars`. T029 en verde salvo el barrido. _Requisitos: 2.1, 2.2_
- [X] T031 [US2] Los sitios de la tabla de research R14:
  - `streams/consumer.py`: `handle_entry` (negocio y canal de la entrada) y `execute_due_turn`;
  - `runtime/dispatcher.py`: `run_turn` (el canal, justo después de `_load_turn`);
  - `streams/outbound.py`: `_drain_tenant`, y el canal por mensaje en `_send_one`;
  - `jobs/consumer.py`: `process_entry` (sustituye el `bound` hecho a mano);
  - `streams/owner_fanout.py`, `streams/meta_coexistence.py`, `streams/grade_consumer.py`, `streams/owner_outbox.py` y `metering/consumer.py`: por entrada.

  `streams/claimer.py` y `billing/process_event.py` no fijan negocio (research R14). Si T028 encuentra otro consumidor, se añade aquí o a esa lista, con su razón.

  Ningún `bind_contextvars` en el worker. T028 y T029 en verde. _Requisitos: 2.1, 2.2, 2.3_

  **Hecho (2026-12-08).** T028 encontró dos más: `push.dispatcher.drain_tenant` y `conversions.dispatcher.drain_tenant`, con ámbito por tanda; `heartbeat`, `scheduler-leader` y `promote-subscriber` no fijan negocio (R14 enmendado, con la razón de cada uno). La coexistencia lo fija en el `drain_once` que comparten sus tres consumidores.

**Checkpoint**: T028 y T029 en verde. **Pendiente**: el 2.3 de los crons que recorren negocios llega con `each_tenant` en la Fase 7 (T048–T053).

---

## Fase 5 — Historia 3: una línea por petición y sin health checks (P2)

**Objetivo**: `http.request` con la ruta como plantilla; nada por los health
checks en verde; nada de la línea de acceso de uvicorn.

**Prueba independiente**: peticiones a una ruta con parámetro, a `/health` y a
una ruta que no existe.

### Pruebas (en rojo antes de implementar)

- [X] T032 [P] [US3] `apps/api/tests/unit/test_http_request_log.py`, con la app de prueba y `capture_rendered()`:
  - `GET` a una ruta con parámetro: una línea con `http.method`, la plantilla en `http.route`, `http.status_code` y `duration_ms`;
  - `/health`, `/health/live`, `/health/ready` y `/health/workers` en verde: ninguna línea; `/health/ready` en 503: su línea;
  - excepción no controlada: estado 500, y la excepción sigue subiendo;
  - ruta inexistente: `http.route = "unmatched"`, sin la ruta pedida;
  - la línea no lleva `path`, cadena de consulta ni cabeceras; los demás logs de la petición siguen llevando `method` y `path`;
  - el logger `uvicorn.access` está en `WARNING`.

  `test_tokens_stay_out_of_request_logs.py` sigue en verde. _Requisitos: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7_

  **Hecho (2026-12-08).** También comprueba que el `CMD` del `Dockerfile` y el `command` de `docker-compose.yml` llevan `--no-access-log`. En los health checks en verde se descarta la línea de `httpx`, que es del cliente de la prueba. Dos pruebas más van contra la app de verdad (`nexus_api.main`):
  - una petición a `/v1` sin ruta pasa por los middlewares de fuera (obsolescencia, tiempo de webhooks), que nunca contestan por su cuenta, y deja una sola línea; `/health`, ninguna;
  - todas las rutas de health reales caen en el filtro de `/health`.

  Nada en `infra/` ni en `docs/` lee la línea de acceso de uvicorn; ninguna tarea de ECS de la API sustituye el `CMD`. Las 12 pruebas de integración que leen logs durante una petición están en verde (270).

### Implementación

- [X] T033 [US3] `LoggingContextMiddleware` en `apps/api/src/nexus_api/core/logging_context.py` (research R4): hora al entrar; al salir, `unbind_contextvars("method", "path")` y `http.request`; 500 y relanzar con una excepción; nada en `/health*` con estado < 400; `unmatched` sin ruta casada. _Requisitos: 3.1, 3.2, 3.3, 3.4, 3.6, 3.7_
- [X] T034 [US3] `--no-access-log` en el `CMD` de `apps/api/Dockerfile` (y en el `command` de la API en `docker-compose.yml`, si lanza uvicorn), y `uvicorn.access` a `WARNING` en `apps/api/src/nexus_api/logging.py`. T032 en verde. _Requisitos: 3.5_

  **Hecho (2026-12-08).** Las claves de `http.request` llevan punto, así que van en un `**{...}` literal: T043 tiene que leer un diccionario literal de claves constantes como campos declarados, no como `**kwargs`. Un 5xx se escribe en `info`, como el resto: el estado está en `http.status_code`.

**Checkpoint**: T032 en verde; `test_tokens_stay_out_of_request_logs.py` en verde.

---

## Fase 6 — Historia 4: los errores se agrupan y se sabe la versión (P2)

**Objetivo**: el tipo de error siempre en `error.kind`, también donde hoy se
pasa solo el nombre del tipo; la versión ya sale desde la Fase 2.

**Prueba independiente**: una excepción registrada y una línea de cada imagen;
las dos llevan tipo y versión.

### Pruebas (en rojo antes de implementar)

- [X] T035 [P] [US4] Ampliar `apps/api/tests/unit/test_096_log_call_names.py`: falla si una llamada de log pasa `error=type(e).__name__`, `error_type=` o `exc_type=`. Lo que va es `error_kind=` (`log-record.md` §2). _Requisitos: 4.1, 4.2_

  **Hecho (2026-12-08).** Falla también con cualquier otro nombre que lleve `type(x).__name__` o `x.__class__.__name__` (así cae `reason=`), y mira las claves de un `**{...}` literal. Fuera, `got_type` de WooCommerce: es la forma del cuerpo, no un error. Visto en rojo con 119 llamadas; control positivo con las seis formas. No sigue alias ni diccionarios armados en otra función (dicho en la prueba).

### Implementación

- [X] T036 [US4] Las 94 llamadas con `error=type(exc).__name__` y las 24 que pasan el tipo con otro nombre pasan a `error_kind=type(exc).__name__`. En `apps/api/src/nexus_api/services/reservations/calendar_sync.py:788, 1404, 1475`, `error_kind=<código>` pasa a `error_code=` y `error_type=<tipo>` a `error_kind=`. Por directorio, uno tras otro. Adaptar las pruebas de T004. T035 en verde. _Requisitos: 4.1, 4.2_

  **Hecho (2026-12-08).** Con un codemod sobre el AST, en bytes y de abajo arriba:
  - 113 cambian solo el nombre a `error_kind=` (95 `error=`, 16 `error_type=` y 2 `reason=`). No se pasan a `error=exc`: así siguen sin el texto de la excepción.
  - 2 `log.exception` (`agent_configs.py`, `tenant_lifecycle.py`) pierden `error_type=`: la excepción viva ya da `error.kind`, cualificado.
  - `calendar_sync.py`, en cuatro sitios y no tres (también `business_read_failed`): `error_kind=<código>` pasa a `error_code=` y `error_type=` a `error_kind=`.
  - `_meta_error` (`reservations/templates.py`): `error_type` a `error_kind`, y `code` a `error_code`, como el resto de llamadas de Meta (`error_code=exc.code`).
  - Amigable (`_log_call`): `error` a `error_kind`; `network_error` se queda, es la causa de red y va aparte.

  Se dejan, fuera de la cuenta: `error_class`/`mapped_to` de `runtime/llm.py` (la 065 los pide así), `cause` de `BuilderUnavailable.log_fields()` y `got_type`. Las otras 52 expresiones con el nombre de un tipo no llegan a un log (códigos, textos de respuesta, métricas). Pruebas adaptadas: `test_la_agenda_llega_a_google.py`, `test_templates_auto.py`, `test_057_agenda_not_ready.py` y `test_amigable_cobro_trace_unit.py`. Nada en `docs/`, `infra/` ni la KB filtra por `error_type`.

**Checkpoint**: T005 (Fase 2) y T035 en verde. La versión en el worker se comprueba en staging (`quickstart.md` §3).

---

## Fase 7 — Historia 5: un evento de cierre por concepto (P3)

**Objetivo**: los cinco eventos de `contracts/events.md` sustituyen a los
sueltos; toda tarea periódica pasa por `run_periodic`.

**Prueba independiente**: un turno completo y una pasada de cron dejan un único
evento de cierre por paso.

### Pruebas (en rojo antes de implementar)

- [X] T037 [P] [US5] `apps/worker/tests/unit/test_inbound_outcome.py`: un `inbound.outcome` por mensaje para cada resultado (`turn`; `gated` con cada uno de los 12 motivos; `duplicate`; `no_turn` con `opted_out` y `reaction`; `tenant_unknown`). `pipeline.run.done` lleva `outcome` (`replied`, `llm_failed`, `handoff`). Escenario 5.1. _Requisitos: 7.1_

  **Hecho (2026-12-09), en dos ficheros**, como T040:
  - `apps/worker/tests/unit/test_inbound_outcome.py`, sin base: las puertas de verdad (`gate_for` con sus hechos, la bolsa, el proxy y el presupuesto) con lo que escriben en la base sustituido. Los 12 motivos salen de esas puertas y se comparan con la lista del contrato. También `turn`, un turno reintentado (`attempt=2`), `tenant_unknown` en el turno y `pipeline.run.done`.
  - `apps/api/tests/integration/test_096_inbound_outcome.py`, contra la base: lo que decide `accept_inbound` (duplicado, que gana a «sin turno»; `no_turn` con `opted_out` y `reaction`; `tenant_unknown` al guardar) y la espera de verdad. Dos mensajes seguidos sin saldo llevan los dos `waiting_reason`; fuera de la audiencia, ninguno. Se escribió después del código: con el despachador de antes, 7 de 7 en rojo.
- [X] T038 [P] [US5] `apps/worker/tests/unit/test_outbound_outcome.py`: un `outbound.outcome` por mensaje para cada uno de los 15 resultados, también `unsupported_channel` y `token_revoked`. Un fallo de Meta lleva su código en `error.code` (escenario 5.2); los reintentos solo dejan sus eventos intermedios. _Requisitos: 7.2_

  **Hecho (2026-12-09), en `apps/api/tests/integration/channels/test_096_outbound_outcome.py`** y no en el worker: casi todos los finales necesitan base (canal, contacto, membresía, ventana de Meta). Usa el `_drain_tenant` de verdad con los adaptadores de mentira de `channels/conftest.py`; `no_channel`, sin base, por `_send_one`. Una prueba compara los resultados probados con los 15 del contrato.
  - Destapó un fallo que ya existía (desde `cde351bd`, TikTok): `failure_code="unsupported_capability"` tiene 22 caracteres y la columna, 20. El `UPDATE` reventaba, la tanda entera se deshacía y el mensaje se reintentaba en cada pasada. Nadie lee ese código; pasa a `no_capability` en T045, y la prueba comprueba que el mensaje queda guardado como fallido.
- [X] T039 [P] [US5] `apps/mcp/tests/test_tool_call_complete.py`: un `tool.call_complete` por llamada con `ok`, `error`, `not_in_whitelist`, `unknown_tool` y `dry_run`; `duration_ms`; ni argumentos ni respuesta; con error, sin mensaje. Y un caso de la herramienta de memoria en `apps/worker/tests/unit/test_inbound_outcome.py`. _Requisitos: 7.3_

  **Hecho (2026-12-09).** 7 casos en `apps/mcp/tests/test_tool_call_complete.py`. Los dos de la memoria (`ok`, y `error` sin mensaje ni el contenido de la memoria) están al final de `test_inbound_outcome.py`.
- [X] T040 [P] [US5] `apps/api/tests/unit/test_llm_call_complete.py` sobre `llm_call`: un evento por llamada lógica con `ok`, `fell_back`, `exhausted` y `failed`; `attempts` suma todos los modelos; `provider`, `elapsed_ms`, `has_tools` y los cuatro recuentos de tokens; `tenant_id` literal. `llm.attempt_failed` sigue saliendo por intento. Además, por el `LLMRouter` real con `InMemoryProvider`, una llamada por `_call_with_resilience` y otra por `_routed` dan **un** evento cada una (las dos llaman a `provider.acomplete`, no la una a la otra). Y un `astream_with_tools` de `LiteLLMProvider` con el transporte simulado: un evento al acabar el flujo, también si el flujo falla a mitad. Escenario 5.4. _Requisitos: 7.6_

  **Hecho (2026-12-08).** `llm_call` en `apps/api/tests/unit/test_llm_call_complete.py` (8 casos). El `LLMRouter` real y el flujo de `LiteLLMProvider` necesitan el worker, así que van en `apps/worker/tests/unit/test_llm_call_complete_router.py` (6 casos). Las llamadas directas de la API (juez, `test_agent`, `prompt_improver`, comprobación de arranque) no registran tokens: dan 0.
- [X] T041 [P] [US5] `apps/api/tests/unit/test_periodic.py` sobre `run_periodic`:
  - con `every ≥ 300`, un evento por pasada;
  - con `every < 300`, un `ok` cada 300 s con `passes`, `counts` sumados y la duración más larga;
  - una pasada fallida da su `failed` en el momento, con el objeto `error`, y el bucle sigue;
  - `<name>.start` y `<name>.stopped`;
  - `each_tenant` fija el negocio de cada iteración, y una excepción de un negocio da `<name>.tenant_failed` sin tumbar la pasada.

  Escenario 5.3. _Requisitos: 2.3, 7.4, 7.5_

  **Hecho (2026-12-08).** 9 casos, con un reloj de mentira que avanza al esperar.
- [X] T042 [P] [US5] `apps/worker/tests/unit/test_periodic_tasks.py`, de la segunda tanda (ver «Estrategia»):
  - toda tarea periódica del inventario de T002 corre por `run_periodic` con el nombre que tiene en `SCHEDULER_TASK_NAMES`;
  - barrido: ya no se emite ningún `<cron>.tick`, `.swept`, `.tick_failed`, `.ok`, `.done`, `.pass` ni `.tick_done`;
  - hereda de T028 la exención de las periódicas: T028 da por periódico todo nombre de `SCHEDULER_TASK_NAMES` que no clasifica, así que aquí, uno que no corra por `run_periodic` pone la prueba en rojo. Si no, un consumidor por negocio añadido al planificador pasaría los dos barridos sin caso.

  _Requisitos: 7.4, 7.7_

  **Hecho (2026-12-09).** Visto en rojo con las 44 antes de migrar ninguna. Seis casos:
  - periódicas = `SCHEDULER_TASK_NAMES` menos `heartbeat` y `grade-consumer` (las dos que T028 clasifica dentro del planificador), y son 44;
  - cada corrutina que `scheduler_tasks` arranca con ese nombre, con `stop` ya puesto, llama a `run_periodic` una vez y con su nombre. `run_periodic` se sustituye en todo módulo que la importó por nombre, también en `nexus_api.core.periodic` para las importaciones perezosas;
  - `tiktok-token-refresh-cron` y `continuous-eval-cron` apagadas escriben solo `<p>.disabled` y no llaman a `run_periodic` (R15, nota 4);
  - barrido de los ficheros de las 44 corrutinas y de los cuatro de la API de la nota 9: ningún `.start`, `.stopped` (los escribe `run_periodic`), `.tick`, `.swept`, `.tick_failed`, `.ok`, `.done`, `.pass` ni `.tick_done`, y ninguno de los cierres con otro nombre de la nota 9. De un f-string se lee su cola fija (`f"{name}.tick_failed"`).
  - y un sexto, del requisito 2.3: todo fichero de esas tareas que abre una `tenant_scoped_session` fija también el negocio en los logs (`each_tenant` o `tenant_log_scope`). Encontró cuatro sitios que no lo hacían (el drenador, el aviso por negocio de `platform-watcher`, dos lecturas de `model_lifecycle` y `_resume_capped` de `wallet_crons`), y ahora llevan `tenant_log_scope`. Es por fichero, no por sesión.
- [X] T043 [US5] `apps/api/tests/isolation/test_096_closing_events.py`, con `_event_sweep.py` (T015):
  - catálogo leído de `specs/096-logs-limpios/contracts/events.md`;
  - nombre literal, sin `**kwargs` (un `**{...}` literal de claves constantes cuenta como sus campos: así va `http.request`, contrato `log-record.md` §3), solo campos declarados (donde se declara `error` se admiten `error`, `error_kind` y `error_code`), ningún campo de texto ni `result`;
  - `tenant_id` explícito donde «Negocio» dice «siempre»;
  - los eventos sustituidos ya no se emiten: `pipeline.skipped.*`, `inbound.persisted`, los 13 finales de `outbound.dispatcher.*`, `tool.error`, `tool.run_failed` y `llm.all_attempts_exhausted`. Los de los crons los barre T042, para que la primera tanda se pueda fusionar sin ellos.

  _Requisitos: 7.1, 7.2, 7.3, 7.6, 7.7_

  **Hecho (2026-12-09).**
  - `_event_sweep.py` lee dos formas más. El alias que elige el nivel (`write = log.warning if … else log.info`, que usan los cierres de herramienta, modelo, entrada y salida) y el `**{...}` literal. `test_49` sigue en verde y una prueba del fichero fija las dos.
  - Los sustituidos se buscan solo en el primer argumento de las llamadas de log: literal, f-string o constante del módulo. Un contador que se llama igual (`nexus_mcp.metrics.TOOL_ERROR = "tool.error"`) no es un evento.
  - Además comprueba que los cinco cierres se escriben en algún sitio.

### Implementación

- [X] T044 [US5] `inbound.outcome` en `apps/worker/src/nexus_worker/runtime/dispatcher.py`: en `accept_inbound` (duplicado, sin turno, negocio desconocido) y en `_apply_gate`/`_open_turn`, con el motivo en `reason`. Fuera `pipeline.skipped.*` e `inbound.persisted`; `pipeline.run.done` gana `outcome`. En `specs/047-la-fabrica-de-agentes/contracts/events.md`, la fila de `inbound.persisted` gana, al final de su celda de campos y **entre paréntesis** (el analizador de `test_49` ignora lo que va entre paréntesis), la nota «(ya no se emite: lo sustituye inbound.outcome, spec 096)». `test_49` en verde después del cambio. Adaptar `apps/worker/tests/unit/test_dispatcher_admin_gate.py`. T037 en verde. _Requisitos: 7.1, 7.7_

  **Hecho (2026-12-09).**
  - **Dónde.** Se escribe en `_run_loaded`/`_run_claimed`, no dentro de `_apply_gate`, que sirve también a `turn_failed`, `llm_failed` y `handoff`, que no son motivos de puerta.
  - **`waiting_reason`.** `_apply_gate` devuelve por qué espera la conversación al acabar, o nada. Lo dice la conversación, no la marca: la marca solo sale cuando una espera empieza. Con `budget_hard_limit` es `turn_limit`, porque espera por el propio corte.
  - **Reintentos.** Un turno que se reintenta vuelve a escribirlo, con el mismo `turn_id`; se cuenta por `message_id` (contrato §1).
  - **Error del proxy.** `pipeline.skipped.llm_proxy_unavailable`, que estaba en error, pasa a `llm_proxy.unavailable`, también en error. El destino del mensaje va en `inbound.outcome`.
  - **`pipeline.run.done`.** Gana `outcome` y también `reason`: el motivo con que la conversación pasa a una persona. Sale de `_run_outcome`, que comparte con `_close_turn`.
  - **Contrato §1, al día.** `agent_id`, que llevaba `inbound.persisted`. `message_id` va vacío con `tenant_unknown` al guardar. `provider` lleva el del canal (`meta_instagram`, `meta_messenger`, no `instagram`).
  - **Lo que se pierde, a propósito.** `wait_message` y `channel_role` del viejo `pipeline.skipped`: el mensaje de espera deja su `outbound.outcome`, y `send_only_channel` ya es el motivo.
  - **Docstrings al día.** También el de `core/admin_gate.py`.
- [X] T045 [US5] `outbound.outcome` en cada final de `_send_one` y `_handle_send_exception` (`apps/worker/src/nexus_worker/streams/outbound.py`), con los 15 resultados del contrato. Fuera los 13 finales de `outbound.dispatcher.*`; `blocked_opt_out` deja de escribir `recipient`. `apps/api/tests/isolation/test_78_otp_code_never_logged.py` pasa a buscar `outbound.outcome` con `outcome="blocked_membership"`, sin perder ninguna aserción. T038 en verde. _Requisitos: 7.2, 9.2_

  **Hecho (2026-12-09).** Un ayudante, `_write_outcome`. Todos los finales llevan `tenant_id` explícito; también `refused`, que antes no lo llevaba.
  - **Niveles.** `info` para lo que es una regla que se cumple (`sent`, `blocked_membership`, `code_expired`, `window_closed`, `opted_out`); `warning` para el resto.
  - **`kind`.** Es `media`, como dice el contrato; antes salía el tipo (`image`…).
  - **Fallos de Meta.** `error.code` lleva el código de Meta o, sin él, el estado HTTP. `meta_subcode` y `fbtrace_id`, que llevaba `meta_social_refused`, quedan declarados en el contrato §2.
  - **Lo que deja de salir.** `idempotency_key` solo sale en `picked_up`.
  - **Fallo de T038 arreglado.** `failure_code` pasa a `no_capability`.
- [X] T046 [US5] `tool.call_complete` al volver de `MCPRegistry.dispatch` y de `_dispatch_memory_tool`. Fuera `tool.error` y `tool.run_failed`; `tool.approval` y `tool.whitelist_violation` se quedan. Adaptar `apps/api/tests/unit/connectors/test_drop_blank_tools.py`. T039 en verde. _Requisitos: 7.3_

  **Hecho (2026-12-08).** `test_drop_blank_tools.py` no lee eventos de herramienta: nombra `connector_reconcile.tick_failed` en un docstring, que es un cierre de cron. Pasa a T050.
- [X] T047 [US5] `llm.call_complete` desde `llm_call` (T011), con los campos del contrato y `tenant_id` literal. `_record_call` deja de escribirlo y sigue con la medición. Fuera `llm.all_attempts_exhausted`. Las cinco llamadas directas ya pasan por `llm_call`. T040 en verde; `test_49` y `test_response_model_is_served.py` siguen en verde. _Requisitos: 7.6, 7.7_

  **Hecho (2026-12-08).** `llm_call` deja `current_llm_call()` en un `ContextVar`; `_record_call` le pasa el proveedor y el uso (`served`).
- [X] T048 [US5] `apps/api/src/nexus_api/core/periodic.py`, nuevo: `run_periodic` y `each_tenant`, con la firma que fijó el inventario de T002. Nunca deja morir el bucle. T041 en verde. _Requisitos: 2.3, 7.4, 7.5_

  **Hecho (2026-12-08).** Sin tareas migradas todavía: eso es la tanda 2 (T049–T053).
- [X] T049 [US5] Los dos ayudantes parciales pasan a llamar a `run_periodic`: `wallet_crons._loop` (5 crons) y `reservations_cron.run_for_reservation_tenants` (4), con `pass_over_tenants` sobre `each_tenant`. _Requisitos: 2.3, 7.4, 7.5_

  **Hecho (2026-12-09).** Los dos ayudantes reciben el nombre de `SCHEDULER_TASK_NAMES` (con guiones); el prefijo sale igual. `_loop` lleva una función que pasa lo que devuelve el `tick` a recuentos (`rates`, `partners` y `shortfalls`, `sent`, `mismatches`, `resolved`); `pass_over_tenants` devuelve los de `each_tenant` y pasa a enteros lo de cada negocio: el `Tick` de `reservations`, `noreply` en ofertas, `rows` en avisos y el diccionario del calendario. `<p>.tenant_failed` lo escribe `each_tenant`, con el objeto `error`.
- [X] T050 [US5] Migración de las tareas de `apps/worker/src/nexus_worker/streams/*_cron.py` que quedan, según el inventario. Su `<cron>.tick`, `.swept`, `.tick_failed`, `.ok`, `.done`, `.pass` y `.tick_done` pasan a los `counts` del cierre; los eventos de detalle se quedan. `ops.meta_reconciliation` se sigue escribiendo tal cual (T003). _Requisitos: 2.3, 7.4, 7.5, 9.1_

  **Hecho (2026-12-09).** Las 25 de `streams/*_cron.py` que no son de T052. Lo que cambia además del cierre:
  - **Un negocio que falla ya no corta la pasada** (las (C) del inventario): `reminder`, `cost-rollup`, `whatsapp-health`, `tiktok`, `meta-social`, `connector-reconcile`, `ad-referral-retention`, `cobranza` (ahora también al leer la política) y el paso `delete_expired_runs` de `data-retention`, por `each_tenant`. `agent-sales-poll`, `continuous-eval`, `inbox-autoclose` y `meta-reconciliation`, que ya seguían, pasan también por `each_tenant`; `schedule-dispatch` fija el negocio por fila y `reservation-templates` por negocio, con `tenant_log_scope`, sin cambiar su bucle ni lo que devuelven a las pruebas.
  - **Renombres** (R15, notas 7 y 8): `cobranza_reminder_cron.swept` → `.tenant`; `meta_reconciliation.tenant_failed` → `meta_reconciliation_cron.tenant_failed`; `tiktok_token_refresh.disabled` → `tiktok_token_refresh_cron.disabled`; `continuous-eval` apagada escribe `continuous_eval_cron.disabled` y vuelve.
  - **Cierres que salen de la API:** `model_lifecycle.tick` se quita (los recuentos, con `report_counts`); queda `model_lifecycle.applied` solo cuando se retira algo o cambia un precio, con los nombres, que no caben en `counts` (R15, nota 10). `support.lifecycle.pass` se quita; `run_lifecycle_once` ya devolvía los recuentos.
  - `partner_charges_cron.tick` y `partner_receipt_cron._maybe_emit` devuelven sus recuentos; `wallet_renewal_cron.swept` se quita (`sweep_once` ya los devolvía).
  - `test_drop_blank_tools.py`: el docstring nombra el cierre nuevo.
- [X] T051 [US5] Lo mismo en `billing/*_cron.py` y `signup/*_cron.py`. _Requisitos: 2.3, 7.4, 7.5_

  **Hecho (2026-12-09).** `expire-credit-cron` (`partners`) y `expire-signups-cron` (`expired`); sus `.swept` se quitan y `sweep_once` sigue devolviendo el número.
- [X] T052 [US5] Lo mismo en el resto de tareas periódicas del inventario: `platform_watcher` (sigue escribiendo `platform_alert`), los barridos del dueño, `isolation-watcher`, el drenador de `apps/api/src/nexus_api/core/metrics.py:173` y `service_memberships`. `leader.term_failed` no cambia de nombre. _Requisitos: 2.3, 7.4, 7.5, 9.1_

  **Hecho (2026-12-09).** También `operator-alerter` y `memory-versions-retention-cron`, que el inventario cuenta aquí. `operator-alerter`, `isolation-watcher` y los dos barridos del dueño pasan a `each_tenant` (un negocio que falla ya no corta la pasada). `service_memberships.tick` se parte en `_tick_tenant` y `each_tenant`: `membership.tick_failed` pasa a `service_memberships_cron.tenant_failed`. El drenador vacía la cola lote a lote en cada pasada y, con `stop`, acaba tras el lote en curso, como antes; cuenta `persisted` y `failed`. **Decidido sin Luis (R15, nota 3):** la API también lo arranca, así que escribe `cron.run_complete` con servicio `api`; el contrato `events.md` §4 lo admite para esa tarea.
- [X] T053 [US5] `bootstrap.py` al día con lo anterior. T042 en verde; T043 sigue en verde. _Requisitos: 7.4, 7.7_

  **Hecho (2026-12-09).** `bootstrap.py` no cambia: ninguna firma `run_*` cambió. T042, T043, T028 y `test_bootstrap_split.py` en verde.

T049–T053 van en serie y sin `[P]`: todas tocan `bootstrap.py` o su contrato de nombres. Después de **cada una**: la suite del worker, `test_bootstrap_split.py` y `./scripts/verify.sh lint`. Por ahí rompió la tubería dos veces: specs 003 y 005, un cron nuevo en `bootstrap.py` que faltaba en su contrato de nombres.

**Checkpoint**: T037–T043 en verde; T003 y `test_49` en verde. Con `each_tenant`, el 2.3 de la Historia 2 queda completo.

---

## Fase 8 — Historia 6: pgbouncer solo escribe lo que importa (P3)

**Objetivo**: sin líneas de conexión ni estadísticas; los fallos de login se
siguen viendo. El cambio ya está hecho y aplicado en staging (T013, T014).

- [X] T054 [US6] Comprobación en staging tras T014: líneas de `/nexus/staging/pgbouncer` en una hora, antes y después (baja ≥ 95 %, CE-007). Una conexión con contraseña equivocada contra pgbouncer deja su línea. Solo se puede medir en staging: en local no hay pgbouncer. Antes de fusionar, lo que se prueba es la configuración (T007), y se acepta así (`quickstart.md` §3). _Requisitos: 6.1, 6.2, 6.3_

  **Hecho (2026-12-09).** Staging corre `nexus-staging-pgbouncer:5` desde el 2026-12-07 a las 22:57 UTC, con las tres variables a `"0"`. La configuración llegó con el `apply` de T014; no espera a la fusión.

  | Ventana (UTC) | Líneas | De ellas, `pooler error` |
  |---|---|---|
  | 2026-12-01 07:00 → 2026-12-02 07:00 (antes) | 17.934 | 0 |
  | 2026-12-08 07:00 → 2026-12-09 07:00 (después) | 138 | 138 |

  - **CE-007: baja del 99,2 % en 24 h.** Hora a hora contra la misma hora de la semana anterior, la peor completa es la de las 04:00 del 2026-12-09: 26 frente a 639, un 95,9 %. La de las 07:00, aún abierta a las 07:56, llevaba 34 frente a 643 (94,7 %), todas `client_login_timeout`.
  - **Antes**, una hora típica (2026-12-02, 07:00) tenía 643 líneas:

    | Clase | Líneas | Variable |
    |---|---|---|
    | `closing because` | 286 | `LOG_DISCONNECTIONS` |
    | `login attempt` | 275 | `LOG_CONNECTIONS` |
    | `stats:` | 60 | `LOG_STATS` |
    | `new connection to server` y `SSL established` del tramo hacia Aurora | 22 | `LOG_CONNECTIONS` |

    Todas desaparecen.
  - **Lo que queda** son avisos `pooler error: client_login_timeout`, que ya salían antes del cambio (129 el 2026-12-03 y 27 el 2026-12-04). Son errores del pooler y deben seguir, por el 6.3. Si una de sus ráfagas cae en una hora concreta, esa hora puede quedar cerca del 95 %; por eso la cifra de referencia es la de 24 h.
  - **6.3, el login fallido.** A las 07:55:08 UTC, un `asyncpg.connect` desde la tarea de la API por ECS exec, con usuario `nexus` y una contraseña inventada, contra `pgbouncer.nexus-staging.internal:5432`.
    - El cliente recibe `password authentication failed`.
    - pgbouncer escribe `WARNING C-…: nexus/nexus@<ip>:<puerto> pooler error: password authentication failed` a las 07:55:10.
    - En staging nada vigila esa línea: `db_auth_failures` solo existe en prod y no lee el grupo de pgbouncer.
  - **Hallazgo, fuera de esta spec.** 165 de los `client_login_timeout` del 2026-12-08 y el 2026-12-09 llevan `(nodb)/(nouser)` y vienen de la IP de la tarea viva del scheduler de staging. Esa tarea corre todavía la imagen de `develop`: abre conexiones que no llegan a autenticarse en 60 s.

**Checkpoint**: CE-007 medido.

---

## Fase 9 — Pulido y cierre

- [X] T055 [P] `docs/logs.md`, nuevo (plan §6): qué escribe la cadena, el seudónimo y su clave, las zonas sin texto, cómo pasar un error (`log-record.md` §2), cómo fijar el negocio, cómo escribir un evento de cierre y cómo se prueba. Enlaza a los contratos. _Requisitos: 1.1, 2.1, 4.1, 7.7_

  **Hecho (2026-12-09).** Además de lo pedido, la guía de cómo escribir un log (nombres reservados, nada de `**kwargs`), los campos exentos y cuándo usarlos, cómo escribir una tarea periódica con `run_periodic` y `each_tenant`, `http.request` y la tabla de pruebas de la spec. El docstring de `log_pipeline.py` ya apuntaba a este documento.
- [X] T056 [P] Buscar los eventos sustituidos donde se **leen**, no donde se emiten (eso lo barre T043): `docs/`, `scripts/`, `infra/`, el código de `apps/*/src` y `apps/admin` que consulte logs por nombre de evento, y la KB (`/Users/lmatos/Work/Auphere/nexus/`), sobre todo consultas de Logs Insights en runbooks y notas de diagnóstico. Pasarlas a los eventos nuevos. _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.6_

  **Hecho (2026-12-09).** La lista de lo retirado sale del diff: 152 nombres que se emitían en `c64d2439` y ya no. Se buscaron en `docs/`, `scripts/`, `infra/`, `.github/`, `apps/` y la KB; también las consultas de Logs Insights que leían campos que cambiaron de forma (`error` como texto, `exception`).
  - **Cambiado en el repo:**
    - `docs/paso-a-produccion-2026-11-10.md`, líneas 163, 166, 170, 171 y 249: el evento nuevo junto al viejo; lo visto entonces queda como se vio.
    - `docs/runbooks/amigable-cobro.md`: `error` pasa a `error.kind`, en la tabla de campos y en la consulta.
    - `apps/api/RUNBOOK.md`: las dos consultas de `/nexus/<entorno>/migrate` leen `error.kind` y `error.message`.
    - El docstring de `_drop_blank_tools`: `connector_reconcile_cron.tenant_failed`.
  - **Cambiado en la KB:**
    - `RUNBOOK-tres-puertas-antes-de-main.md`;
    - `verticals/cobranza_v1.md`;
    - una nota en la investigación de señales de Auphi: `tool.call_complete` da la tasa de fallo por herramienta.
  - **No se tocan:**
    - Los registros con fecha (`sessions/`, informes, auditorías, `bugs/`, el runbook del corte a AWS ya hecho y las incidencias de QA): dicen lo que se vio entonces.
    - Los contadores en memoria `tool.error` y `connector.tool.error` (`nexus_mcp/metrics.py`, `architecture/mcp-registry.md`): no son logs.
  - **Nadie consulta logs por nombre desde el código:** ni `apps/admin` ni `apps/console` usan CloudWatch Logs.
- [X] T057 [P] Velocidad en `apps/api/tests/unit/test_log_pipeline.py`: 10.000 líneas típicas (con un `thread_id`, un error y un texto de 200 caracteres) por la cadena completa, por debajo de 50 µs de media por línea (plan, «Objetivos de rendimiento»). _Requisitos: 1.5_

  **Hecho (2026-12-09), cambiada en T064.** Era `test_a_typical_line_costs_under_50_microseconds`, con la mejor de tres rondas: 18,4 µs por línea en local. En `ci` dio 69,3 µs, y ahora la prueba es `test_a_typical_line_costs_under_four_times_the_previous_chain`. Vista en rojo con un tope de 1 µs antes de dejarla en 50. Las líneas van dentro de un turno, con 100 clientes distintos para que la caché del HMAC no lo resuelva todo.
- [X] T058 `/cso` sobre el cambio (secreto nuevo y variable de entorno nueva, regla del CLAUDE.md del workspace; y la garantía 6 de aislamiento, que toca US2 con `tenant_log_scope`). Un hallazgo alto o crítico bloquea hasta mitigarlo o aceptarlo por escrito. _Requisitos: 1.4, 1.6_

  **Hecho (2026-12-09).** Sobre `c64d2439..HEAD`, en solo lectura. **Ni críticos ni altos.**
  - **LOW, del diff, arreglado.** `ops/dlq.py`: `error=safe_cause(str(exc))` pasó a `error=exc` y perdió la limpieza de comillas, correos y números con separadores, con entradas que son mensajes de clientes. `ops.dlq.failed` se escribe ahora dentro de `no_text_zone()`. Prueba `test_a_failure_does_not_log_what_the_entry_carried`, vista en rojo.
  - **LOW, del diff, aceptado:**
    - La red solo ve dígitos seguidos. Un teléfono con separadores en un texto libre pasa. Queda escrito en `data-model.md` §5 y en `docs/logs.md`.
    - El guarda de la clave abre con un nombre de entorno que no sea `staging`, `production` ni `prod`, y no pide longitud mínima. Terraform solo pone `staging` o `production`. No se añade la longitud: los secretos no se pueden leer para comprobar la suya, y un tope mal puesto tumbaría el arranque.
  - **LOW, anteriores a la spec, sin tocar:**
    - **`media_fetch.failed` y `webhook.tiktok.media_download_failed`** registran la URL firmada del adjunto en el CDN de Meta (`url:` en `media_provider_id`). Quien lee los logs podría bajarlo mientras la URL sigue viva.
    - **`webhooks/meta.py`:** `bind_tenant` dentro del bucle de elementos de un lote, sin deshacerse. Las líneas de un elemento escritas antes de resolver su negocio (`channel.unresolved_event`, `webhook.meta.element_failed`, `webhook.meta.batch_error`) pueden salir con el negocio del anterior. Es la API, fuera del requisito 2, que es del worker. Arreglarlo pide su prueba de aislamiento. Sin mirar `meta_social.py` ni `tiktok.py`.
    - **La migración** (`alembic/env.py`) usa `fileConfig` y un motor sin `hide_parameters`: no pasa por la cadena.
  - **INFO:**
    - La clave del seudónimo equivale a acceso a datos personales. Con ella, los móviles españoles se invierten en minutos. El permiso nombra el ARN, sin comodines.
    - Un diccionario en un campo de seudónimo se saltaría la red. Hoy ninguna llamada lo hace.
    - La garantía 6 se sostiene: `bound_contextvars` restaura al salir, no hay `bind_contextvars` en el worker y `each_tenant` sigue abriendo la sesión por negocio dentro de `fn`.
- [X] T059 `./scripts/verify.sh lint` y `./scripts/verify.sh py` en verde: esta spec toca las dos imágenes enteras. `js` y `mobile` no se tocan. _Requisitos: 8.4_

  **Hecho (2026-12-09), con la regla de Luis del 2026-10-30.** Fuera del camino a `main` no se corren suites completas, así que no se ha corrido `verify.sh py`. Lo que sí:
  - `verify.sh lint` en verde.
  - Una vez, todas las pruebas que toca la spec, sobre `nexus_test_096`:
    - API: 27 ficheros, 307 en verde;
    - mcp: 2 ficheros, 18 en verde;
    - worker: 6 ficheros más `test_bootstrap_split.py`, 105 en verde.
  - Un barrido de las pruebas no tocadas que lean alguno de los 152 eventos retirados: no hay ninguna. Las ocho que los citan son de la spec y los citan para comprobar que no vuelven.

  `verify.sh py` entero lo corre `ci` en el PR a `main` (T063).
- [X] T064 Los dos rojos de `ci` en el PR #102 (2026-12-09, run 48261233123), antes de fusionar. Los dos son de pruebas de la spec; ninguno es del producto. _Requisitos: 1.5, 2.1_
  - **Tramo 2, `test_096_turn_logs_carry_their_tenant`.**
    - Qué pasó: una línea DEBUG de `redis.asyncio.connection` («Failed to enable maintenance notifications»), sin negocio, cayó en el tramo de una entrada.
    - Por qué: redis la escribe al abrir una conexión. La abrió el lector del consumidor (`run_inbound_consumer`) o el sondeo de turnos, que corren a la vez que el `_slot_worker` que procesa la entrada.
    - Qué falla: el arnés reparte las líneas por su posición en la salida y da por hecho que solo escribe la unidad. `handle_entry` no llama a Redis antes de `tenant_log_scope`.
    - Arreglo, en `_turn_world.py`:
      - el bucle del consumidor lleva la marca `loop` en el contexto de logs (`TASK_KEY`);
      - cada unidad (entrada, turno o envío) la cambia por la suya, también un turno que el sondeo corra mientras se consume, que ahora tiene su tramo;
      - `lines_in` cuenta las líneas de su unidad y las que no llevan marca. Una línea que perdiera el contexto, por ejemplo por un hilo o por `clear_contextvars`, sigue contando;
      - la prueba comprueba además que ninguna línea del bucle lleva negocio.
    - En rojo antes de arreglarlo: el lector escribe en cada lectura.
  - **Tramo 3, `test_a_typical_line_costs_under_50_microseconds`** (ahora `…_under_four_times_the_previous_chain`).
    - Qué pasó: 69,3 µs por línea en el runner, frente a 18,4 en local. El tope absoluto de 50 no se cumple en hardware de tipo runner, que se parece más a Fargate que el Mac.
    - Por qué no subir el número: un tope de reloj absoluto en una máquina compartida falla a ratos con cualquier cifra.
    - Arreglo: la prueba mide también, en el mismo proceso y con tiempo de CPU del hilo, una línea por la cadena de antes (structlog con JSON, sin limpieza), y el tope pasa a ser una proporción entre las dos.
    - Además, deja las dos cifras en el junit (`record_property`) para calibrar con datos.
    - Se enmiendan el objetivo del plan y la nota de T057.
  - **Antes de volver a subir:** `develop` recibió la 097 (PR 101). Sobre la fusión con `origin/develop`, en un worktree aparte y sin commit, se corren los barridos de la spec y `verify.sh lint`.
  - **Estado (2026-12-09).**
    - Tramo 2: en rojo con el lector escribiendo y en verde con el arreglo (las 16 de `test_096_turn_logs_carry_their_tenant.py` y `test_096_turn_world.py`). En producción esa línea de redis no sale, porque es DEBUG y prod escribe desde INFO; un WARNING por el mismo camino sí saldría, y por eso el arnés no filtra por nombre.
    - Tramo 3: en rojo con un tope de 1 (2,68 veces) y en verde con 4. En local (ARM), 19,9 µs frente a 7,2 µs: 2,76 veces. Del runner (x86) aún no hay cifra; se lee `log_line_ratio` en el junit de la próxima ejecución y, si queda cerca de 4, se ajusta el tope.
    - La fusión con `develop` destapó un tercer rojo, que `ci` aún no había visto. `test_096_log_call_names` falla porque la 097 escribe `error_type=` en `reservation_calendar.link_not_consumed` (`services/reservations/calendar_sync.py`); es la única que queda en el árbol fusionado. Con `error_kind=`, sobre la fusión pasan:
      - API: 113, entre los barridos de aislamiento, `test_096_log_call_names`, `test_096_alarm_inputs`, `test_096_infra_logs`, `test_log_pipeline` y `test_periodic`;
      - worker: 12, `test_bootstrap_split` y `test_periodic_tasks`;
      - `verify.sh lint`, en verde.
    - Con la versión final del arnés: 95 en verde (las cuatro pruebas de aislamiento con turnos y `test_log_pipeline`) y `verify.sh lint` en verde.
    - Falta:
      - el commit de esto;
      - fusionar `develop` en la rama, con ese cambio de una línea en el mismo commit;
      - sobre la fusión, las pruebas de los ficheros que tocan la 096 y la 097, y el barrido de lectores en lo nuevo de `develop`;
      - subir y ver `ci` en verde.
    - **Cerrado (2026-12-09).**
      - Commits: ae1e97fb (arreglos) y a03477af (fusión de `develop`, con el cambio a `error_kind`).
      - Sobre la fusión: API 350, worker 12 y `verify.sh lint`, en verde; el barrido de lectores no encontró nada más.
      - `ci` (run 48272718706): 19 de 19 en verde. El #102 está fusionado en `develop`.
      - En el runner (x86, Python 3.11): 70,4 µs frente a 23,8, 2,96 veces. El tope de 4 se queda: lo medido cabe con margen.
- [ ] T060 Después de fusionar en `develop` y desplegar en staging: las comprobaciones de `quickstart.md` §3 (versión, health checks, 5xx por ruta, teléfono en claro, `tenant_id`, crons, alarmas), con las cifras de CE-001 a CE-007 contra una hora de la semana anterior. Se anotan aquí. _Requisitos: 1.1, 2.1, 3.3, 5.1, 7.4, 9.1_

  **En curso (2026-12-09).** Despliegue a staging de 1ac8a973 terminado a las 10:19 UTC.
  - **Versión (CE-005).** Toda línea de nuestra cadena lleva `version=1ac8a973…`, en los cinco servicios. Sin versión quedan solo:
    - las tareas viejas mientras se paraban;
    - el contenedor ADOT, que no es imagen nuestra;
    - en cada worker, 14 líneas al arrancar que no pasan por `logging`: 12 «Provider List» que LiteLLM imprime a stdout y un aviso de deprecación de LangGraph (2 líneas). En la API, solo el aviso.
  - **Health checks.** `/health/ready` y `/health/live` en verde no escriben nada, y uvicorn ya no escribe su línea de acceso. En diez minutos, la API nueva escribió una sola línea, la pasada de `isolation-event-drainer`.
  - **`http.request` (CE-004).** Tres peticiones sin credenciales, cada una con su línea:
    - `/console/me` → 401;
    - `/admin/tenants/{tenant_id}` → 401, con la plantilla y no el UUID;
    - una ruta inexistente → `unmatched`, 404.

    La consulta de 5xx por ruta corre; desde el despliegue no ha habido ninguno.
  - **Crons (CE-006).** En diez minutos aparecen los 42 del planificador y el de la API, todos `ok`. Los tres que no aparecen están bien:
    - `continuous-eval-cron` y `tiktok-token-refresh-cron` están apagados en staging y dejan su `.disabled`;
    - `weekly-suggestions-cron` no se arranca desde el 2026-11-10.
  - **Alarmas.** En staging hay dos filtros de métricas, `ops.meta_reconciliation` y `platform_alert`, y los dos eventos se siguen escribiendo. Sus métricas no tuvieron datos ni la semana pasada ni hoy: solo cuentan cuando salta una alerta.
  - **Dígitos en claro.** Barrido de secuencias de 8 o más dígitos en todos los grupos desde el despliegue: tres coincidencias y ninguna de un cliente. Es la cuenta de AWS dentro de un ARN; la red la tapa en el ARN de STS y no en el nombre del bucket, cosmético. Esas líneas destapan un fallo de antes de la 096: el planificador no tiene `s3:DeleteObject` sobre el bucket de medios y no borra los adjuntos de los tickets (`support.uploads.delete_failed`, AccessDenied).
  - **Volumen, referencia de antes:** la API escribió 861 líneas el 2026-12-02 de 10:20 a 11:20 UTC, y 626 el 2026-12-08 a esa hora.
  - Falta, tras 48 h de pruebas en staging (decisión de Luis, 2026-12-09; hacia el 2026-12-11):
    - CE-001 y CE-002, sobre los turnos de esas pruebas;
    - CE-003, frente a las mismas horas de la semana anterior;
    - el ritmo de `cron.run_complete` frente al tope de 200.000 al mes.
- [X] T061 KB: la fila de A1 en `decisions/ADR-051-observabilidad-en-datadog.md` pasa a «en staging», con el PR. _Requisitos: constitución §IX_

  **Hecho (2026-12-09).** La fila de A1 dice «en staging» desde el 2026-12-09, con el #102 fusionado en `develop` (1ac8a973), y lo que falta: el `apply` de prod antes de `main` y las cifras tras 48 h de pruebas.
- [X] T062 Decisión del paso a producción (plan, «Orden de despliegue», paso 5). Luis la delegó el 2026-12-07; **excepción acotada**: el `apply` de prod va justo antes de fusionar en `main`, a una hora tranquila. Escrita en el plan. _Requisitos: 1.6_
- [ ] T063 Con esa decisión, el `apply` de prod de T013, con la misma condición de parada que T014. Después, fusión en `main`. _Requisitos: 1.6, 6.1, 6.2, 6.3_

---

## Dependencias y orden

### Entre fases

- **Fase 1**: sin dependencias. T001 es de Luis y bloquea T014.
- **Fase 2**: después de la 1. **Bloquea todas las historias.** T014 va antes de la primera fusión en `develop`, y la Fase 2 es esa primera fusión, justo después de T014.
- **Fase 2b**: T015 antes de T043; T016 antes de T017, T018 y T028.
- **Historias**: todas después de la Fase 2.
  - US1, US2, US3 y US4 son independientes entre sí. Comparten ficheros en las conversiones (T026, T027, T036) y en `logging_context.py` (T030, T033): esas tareas van en serie, no a la vez.
  - US5 depende de la Fase 2 (`llm_call`, la zona) y de T030 (`each_tenant` usa `tenant_log_scope`).
  - US6 solo mide: depende de T014.
- **Fase 9**: al final. T062 puede ir en cualquier momento; T063 solo después de T062.

### Dentro de cada historia

Pruebas en rojo, luego implementación, luego el checkpoint con sus pruebas en
verde. Las conversiones por directorio van una detrás de otra.

### En paralelo

- Fase 1: T002, T003 y T004.
- Fase 2: T006, T007 y T012, mientras se escribe T008.
- Cada historia: sus pruebas `[P]`.
- Pulido: T055, T056 y T057.

## Ejemplo en paralelo: Historia 1

```bash
# Las cinco pruebas de la historia, a la vez:
Task: "test_096_logs_carry_no_customer_id.py en apps/api/tests/isolation/"
Task: "test_096_logs_carry_no_message_text.py en apps/api/tests/isolation/"
Task: "test_096_log_calls_pass_no_exception_text.py en apps/api/tests/isolation/"
Task: "Casos del seudónimo en apps/api/tests/unit/test_log_pipeline.py"
Task: "Clave en apps/api/tests/unit/test_config.py"
```

## Estrategia

### Lo que necesita A2 primero (unos 5 días)

Fase 1, Fase 2 (con T014), Fase 2b, **US1**, **US2**, **US4** y la medición de
**US6**: los Requisitos 1, 2, 4, 5 y 6. Con eso los logs pueden salir a un
tercero. La primera fusión en `develop` es la Fase 2, justo después de T014;
después, cada historia se fusiona cuando su checkpoint está en verde. Cada
fusión despliega en staging.

### Después (unos 4–5 días)

US3 y US5. US5 es la más grande, por la migración de más de 40 bucles a
`run_periodic`, y se puede fusionar en dos tandas:

1. entrada, salida, herramienta, modelo y `run_periodic` en sí: T037–T041,
   T043–T048;
2. los crons: T042, T049–T053.

Por eso el barrido de los `<cron>.tick` vive en T042 y no en T043.

### Prod

Una sola vez, con todo en `develop` y verificado en staging, tras T062 y T063.

---

## Notas

- `[P]` = otro fichero, sin dependencias pendientes.
- Los commits los ejecuta Luis: el agente entrega el mensaje y para.
- Ninguna prueba hace `skip`. Una prueba que solo pasa con la cadena falsa de `capture_logs` no cuenta.
- Si una tarea descubre que el plan no se sostiene (un bucle que no encaja, una llamada que no se deja convertir), se para y se corrige el plan, no se improvisa al lado.
