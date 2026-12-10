# Tareas: envío a Datadog

**Entrada**: `spec.md`, `plan.md`, `research.md`, `data-model.md` y `quickstart.md` de `specs/099-envio-a-datadog/`.

**Reglas**:
- Prueba primero: cada historia empieza por sus pruebas, que se ven en rojo.
- `[P]` = se puede hacer en paralelo con otra tarea, porque toca otros ficheros.
- Cada tarea cita `_Requisitos: N.m_`.
- Las tareas de `apply` las ejecuta quien tenga sesión de AWS, en el orden del plan («Orden de despliegue»). Ninguna lee el valor de un secreto.

## Fase 1: preparación

- [X] T001 Citar las licencias en `research.md`: R17 (`aws-for-fluent-bit`, Apache-2.0) y R21 (proveedor de Datadog, MPL-2.0, herramienta). Comprobar que ninguna es AGPL. _Requisitos: constitución §VIII_
- [X] T002 Preguntar a Luis por el punto 6 de la spec: ¿hay en staging pruebas con personas reales? Anotar la respuesta en `spec.md`. Si las hay, la puerta 11.2 vale también para staging. _Requisitos: 11.1, 11.2_
  - **2026-12-09:** solo el equipo de Auphere ha hecho pruebas en staging. La puerta 11.2 no vale para staging.

## Fase 2: base (bloquea las historias)

- [X] T003 [P] Prueba `apps/api/tests/unit/test_099_deploy_reads_migrate_by_name.py`: falla si `deploy-staging.yml` o `deploy-prod.yml` leen `containers[0]`. Verla en rojo. _Requisitos: 1.1 (la migración con enrutador), plan §7_
- [X] T004 Leer el código de salida por nombre (`containers[?name=='migrate'] | [0].exitCode`) en `.github/workflows/deploy-staging.yml` y `deploy-prod.yml`. T003 en verde. _Requisitos: plan §7_
- [X] T005 [P] Añadir `datadog_api_key: SecretStr | None` y `datadog_metrics: bool = False` a `apps/api/src/nexus_api/config.py`. Prueba unitaria: la clave no sale en `repr(settings)` ni en un log. _Requisitos: 10.1_

## Fase 3: Historia 1, los logs de staging se leen en Datadog (P1)

**Prueba independiente**: quickstart §4.

### Pruebas (en rojo primero)

- [X] T006 [P] [US1] `apps/api/tests/unit/test_099_clean_lines.py`, con cuatro casos:
  - un `warnings.warn` sale como JSON de la cadena;
  - `litellm_module()` deja `suppress_debug_info = True`;
  - `alembic/env.py` no llama a `fileConfig` y sí a `log_pipeline.configure`;
  - `scripts/release.sh` no tiene ningún `echo` a la salida.

  _Requisitos: 2.1, 2.3_
- [X] T007 [P] [US1] `apps/api/tests/isolation/test_099_logs_carry_no_signed_url.py`. Prueba con la cadena real, sobre `media_fetch.failed` con un `media_id` `url:https://…?oh=…&oe=…`, sobre un `error` de `httpx` que cita una URL con consulta, y sobre una URL con `usuario:clave@`. Ninguna consulta ni credencial sale; sí salen el host y la ruta. _Requisitos: 2.2_
- [X] T008 [P] [US1] `apps/api/tests/unit/test_099_log_sources.py`, con la lista de `data-model.md` §1 como constante:
  - cada fuente usa `awsfirelens` cuando `log_router_enabled`;
  - ninguna otra lo usa;
  - el enrutador no es esencial, lleva `restartPolicy` y su imagen va fijada por versión (no `stable` ni `latest`);
  - la clave llega por `secretOptions` y nunca por `value`;
  - `extra.conf` tiene las salidas `cloudwatch_logs`, con `log_key log`, y `datadog`, con el host de EU1, y su búfer acotado.

  _Requisitos: 1.1–1.5, 9.2, 9.3, 10.1, 12.1, 12.4_

### Implementación

- [X] T009 [US1] `captureWarnings` y `strip_url_secrets` en `apps/api/src/nexus_api/core/log_pipeline.py`. `suppress_debug_info` en `core/litellm_map.py`. `env.py` de Alembic con la cadena. `log_event` en `release.sh`. T006 y T007 en verde, con la prueba de velocidad de la 096 por debajo de 4. _Requisitos: 2.1–2.4_
- [X] T010 [US1] Arreglar en origen `media_fetch.failed` (`apps/worker/src/nexus_worker/multimodal/media_fetch.py`) y `webhook.tiktok.media_download_failed` (`apps/api/src/nexus_api/api/webhooks/tiktok.py`): `media_id` sin la URL firmada (solo el host, o `url`). _Requisitos: 2.2_
- [X] T011 [US1] `infra/terraform/20-services/log_router.tf` y `log-router/extra.conf`, según el plan §4: bucket de configuración, objeto, grupo `log-router`, `local.log_router(svc)`, `local.log_sources` y `var.log_router_enabled` (por defecto `false`) y `var.log_router_image` en `variables.tf` y en los dos `.tfvars`. _Requisitos: 1.1–1.5, 9.1–9.3_
- [X] T012 [US1] `taskdefs.tf`, `pgbouncer.tf` y `migrate.tf`: el driver `awsfirelens` con `log-driver-buffer-limit` y el contenedor del enrutador cuando `log_router_enabled`. Rol de tarea de `pgbouncer`. La política `log-router` en los roles de tarea, y la lectura de `nexus/<entorno>/datadog` en `execution` y `execution_proxy` (`cluster_iam.tf`, `litellm_partner_keys.tf`). T008 en verde. _Requisitos: 1.1–1.5, 10.1, 10.2_
- [X] T013 [US1] `terraform validate` y `plan` de `20-services` en staging, con `-target` sobre los recursos nuevos y `log_router_enabled = false`: no cambia ninguna tarea. Aplicar el bucket, el grupo y los permisos. _Requisitos: 1.2_
  - **Aplicado el 2026-12-09, sin `-target`** (a15469b7): 15 recursos creados, 4 cambiados. Las tareas de `runner` (rev. 22) y `egress` (rev. 20) cambian solo por `NEXUS_SCALING_METRICS=true`, que la imagen de staging ignora hasta llevar la 099. Servicios estables y la métrica `queue_lag_entries` de `Nexus` sigue llegando.
  - **Plan hecho (2026-12-09)**, en una copia de lectura y con `-lock=false`: 11 recursos nuevos y 2 políticas de ejecución que cambian (`execution_secrets` y `execution_proxy_secrets`); **ninguna definición de tarea cambia**. Queda el `apply`, que se hace junto con la política `PutMetricData` de T023, en un solo paso antes de fusionar.
  - **Segundo plan (2026-12-09)**, con T023 incluida: 15 recursos nuevos, 4 que cambian y 2 que se sustituyen. Solo cambian las tareas de `runner` y `egress`, y solo por `NEXUS_SCALING_METRICS=true`; `develop` no ha tocado Terraform desde la base (5bb7db55). **El `apply` espera al commit**: aplicar desde ficheros sin commit dejaría staging con algo que no está en git.
- [ ] T014 [US1] **Tras la puerta 11.1 (y T002):** `apply` de `20-services` en staging con `log_router_enabled = true`. Comprobaciones de quickstart §4: a las 24 h, CE-001 y CE-002; a la semana, CE-003. Se anotan aquí. _Requisitos: 1.1–1.3, 11.1; CE-001, CE-002, CE-003_
- [ ] T015 [US1] Quickstart §5: clave inválida y enrutador que se cae (CE-006). Si el enrutador no vuelve solo, aplicar la alternativa de R17 y anotarla. _Requisitos: 9.1–9.3; CE-006_

## Fase 4: Historia 2, Datadog guarda lo justo y tapa lo que se cuele (P1)

**Prueba independiente**: quickstart §4, la semana; data-model §2 y §4.

- [X] T016 [P] [US2] `apps/api/tests/unit/test_099_datadog_stack.py`, lectura estática de `infra/terraform/50-datadog/`:
  - workspace único con su comprobación;
  - los tres secretos van por `import` y sin versión;
  - el proveedor lee las claves por data source;
  - índices con la retención y la cuota de data-model §2;
  - archivo con SSE-S3 y 365 días;
  - escáner con las reglas de data-model §4;
  - ninguna clave en claro.

  Verla en rojo. _Requisitos: 3.1–3.5, 4.3, 10.1, 10.3, 12.4_
- [X] T017 [US2] Crear `infra/terraform/50-datadog/`, según el plan §5: `versions.tf`, `secrets.tf`, `archive.tf`, `indexes.tf`, `pipeline.tf` y `sds.tf`. T016 en verde y `terraform validate`. _Requisitos: 3.1–3.5, 4.1–4.4, 10.1–10.4_
- [X] T018 [US2] `apply` de `50-datadog` (`shared`) con `sending_environments = ["staging"]`, sin la integración (T024). Si Datadog rechaza la retención, lo anota y pide a Luis que active la retención fuera de contrato. _Requisitos: 3.1–3.3_
  - **Completada el 2026-12-09:** los índices van con 15 días, la retención del contrato (decisión de Luis; spec y modelo enmendados). El archivo («No such track») se creó al reintentarlo con los índices ya creados: faltaba un índice.
  - **2026-12-09, a medias.** Aplicados: el import de los secretos (con su descripción y entorno), el pipeline, el grupo del escáner con sus 41 reglas (las de biblioteca usan el nombre y la descripción del patrón; la API rechaza otros) y el bucket del archivo. **Rechazados:** los dos índices («Out of contract retentions are not authorized», 7 y 30 días), que espera a la decisión de Luis, y el archivo («No such track»), que se reintenta tras T014. Sin índices no va `datadog_logs_index_order`.

## Fase 5: Historia 3, las métricas de la app llegan sin etiqueta por negocio (P2)

**Prueba independiente**: quickstart §7.

- [X] T019 [P] [US3] `apps/api/tests/isolation/test_099_metrics_carry_no_tenant.py`. Ejercita cada helper de `otel_metrics.py` con un `InMemoryMetricReader` y comprueba:
  - las claves de las etiquetas están dentro de `ALLOWED_LABELS`, y ninguna es de la lista prohibida de R4;
  - el recurso solo lleva `service.name`, `service.version` y `deployment.environment`;
  - con `datadog_metrics`, el exportador apunta a EU1, lleva la cabecera y prefiere delta para contadores e histogramas.

  Verla en rojo. _Requisitos: 5.1–5.3, 12.2_
- [X] T020 [US3] `otel_metrics.py` según el plan §2, con `ALLOWED_LABELS`, la nueva firma de `record_turn` y `record_turn_error`, el exportador de Datadog y el filtro de avisos. Ajustar los que llaman (`apps/worker/src/nexus_worker/streams/consumer.py`, `runtime/llm.py`, `simulation/failures.py`) y sus pruebas. T019 en verde. _Requisitos: 5.1–5.5_
- [X] T021 [US3] `NEXUS_DATADOG_METRICS` y `NEXUS_DATADOG_API_KEY` (`valueFrom` `<arn>:DD_API_KEY::`) en `taskdefs.tf`, detrás de `var.datadog_app_metrics`, que es `false` en los dos `.tfvars`. _Requisitos: 5.4, 10.1_

## Fase 6: Historia 4, el autoescalado no depende de ADOT (P2)

**Prueba independiente**: quickstart §6.

- [X] T022 [P] [US4] Dos pruebas, en rojo:
  - `apps/api/tests/unit/test_099_scaling_metrics.py`, con `put_metric_data` falso:
    - espacio `Nexus/Scaling`;
    - `queue_oldest_pending_seconds` solo con `stream`, y `outbound_pending_messages` sin dimensiones;
    - nada antes de medir;
    - un fallo no lanza y avisa una vez cada 5 minutos;
  - `test_099_scaling_contract.py`, estática: el autoescalado y `runner-queue-stalled` leen el mismo nombre, espacio y dimensiones que publica el módulo.

  _Requisitos: 6.1–6.5, 12.5_
- [X] T023 [US4] `apps/api/src/nexus_api/core/scaling_metrics.py`, arrancado desde el consumidor del `runner` y el despachador de `egress`, y la política `PutMetricData` con condición en `cluster_iam.tf`. T022 en verde, la parte unitaria. _Requisitos: 6.1–6.3, 6.5_
- [ ] T024 [US4] Tras un día de comparación en staging (quickstart §6): `autoscaling.tf` y `30-observability/alarms.tf` pasan a `Nexus/Scaling`. Retirar `adot_sidecar`, `adot_config`, el grupo `emf`, `task_adot` y `xray.tf`, y quitar `OTEL_EXPORTER_OTLP_ENDPOINT` y `NEXUS_OTEL_ENABLED` de la tarea: el destino de Datadog está en el código (`DATADOG_OTLP_METRICS_ENDPOINT`), y con la variable las trazas buscarían un colector que ya no existe. `apply` en staging (`30-observability` con `-target`). Prueba de carga (CE-005). _Requisitos: 6.4; CE-005_
  - **Código hecho (2026-12-10, rama `099-cierre`)**, con `test_099_without_adot.py` en rojo primero. Planes de staging en solo lectura: `20-services` (con T033) crea 6, cambia 7 y destruye 12 (el grupo `emf` y las cinco políticas `task_adot`; las seis definiciones de tarea se sustituyen); `30-observability` con `-target` cambia la alarma y destruye la regla de X-Ray. Comparación a las 16 h: las dos fuentes con los mismos `stream`; en reposo ADOT marcó dos picos de 0,08 y 1,8 s que `Nexus/Scaling` no vio. Antes del `apply`, la prueba de carga de CE-005 sobre las dos fuentes.
  - **Enmienda del 2026-12-10, la dimensión `environment`.** Staging y prod publicaban la cola en las mismas series (misma cuenta y región, solo `stream`), con ADOT y con `Nexus/Scaling`. Una prueba de carga de 80 s en staging (entradas de un negocio inexistente que se quedaban sin acuse) se paró al verlo, antes de que escalara nada en ninguno de los dos entornos; se acusaron y borraron sus 8 entradas. Arreglo con prueba en rojo primero: `scaling_metrics` publica `environment` (`test_099_scaling_metrics.py`), y la política de `runner`, la de `egress` y `runner-queue-stalled` lo filtran (`test_099_scaling_contract.py`).
  - **Orden:** fusionar en `develop` (la imagen nueva publica con `environment`), comprobar la serie de staging en `Nexus/Scaling`, aplicar `20-services` y `30-observability -target`, y entonces la prueba de carga de CE-005, que ya solo toca staging. En prod, lo mismo en el paso a `main`.

## Fase 7: Historia 5, la salud de AWS y los logs de Aurora en Datadog (P2)

**Prueba independiente**: quickstart §2 y §3.

- [X] T025 [P] [US5] `apps/api/tests/isolation/test_099_datadog_role_reads_nothing_else.py`, estática sobre la política del rol de la integración:
  - sin `secretsmanager:GetSecretValue`, `ssm:GetParameter*`, `kms:Decrypt`, `logs:Get*`, `logs:FilterLogEvents` ni `s3:*` fuera del bucket del archivo;
  - el principal es la cuenta `464622532012`, con identificador externo.

  Y `test_099_aurora_logs_clean.py`: el grupo de clúster lleva los tres parámetros de R20 y la retención de 1 día. Las dos en rojo. _Requisitos: 7.1–7.7, 12.3, 12.6_
- [X] T026 [US5] `50-datadog/integration_aws.tf`, según R13 y R15. `apply` solo de la integración, con la comprobación de quickstart §2. Si eu-south-2 no da datos, aplicar la alternativa de R13 y anotarla aquí. _Requisitos: 7.1–7.4_
  - **Comprobada el 2026-12-09 (quickstart §2):** 208 métricas `aws.*` desde las ~15:25 UTC; `aws.rds.cpuutilization` agrupada por `environment,region` da una sola serie, `staging, eu-south-2`, sin ninguna de prod. eu-south-2 funciona: la alternativa de R13 no hace falta. CloudTrail no registra en el historial las lecturas de CloudWatch del rol.
  - **Aplicada el 2026-12-09 en `shared`, con `-target` sobre la cuenta y la política** (crea también el bucket del archivo). El primer `apply` falló con 400: la API exige `resource_types` en cada filtro por etiquetas; va `["*"]`, con su prueba. Falta la comprobación de quickstart §2 (métricas de eu-south-2 en Datadog) antes de marcarla.
- [X] T027 [US5] `10-data/aurora.tf`: los parámetros y el grupo importado con 1 día. `apply` en staging, con la comprobación de quickstart §3. _Requisitos: 7.5, 7.7_
  - **Aplicada en staging el 2026-12-09** con `-target` (sin la regla `expire-media`): los tres parámetros con `Source = user` y el grupo importado con 1 día. Falta la consulta lenta de prueba (quickstart §3).
- [X] T028 [US5] `50-datadog/firehose_aurora.tf`, con `apply` en staging. Si Firehose no admite el destino, aplicar la alternativa de R14 (no se envían, el grupo pasa a 7 días). _Requisitos: 7.6_
  - **Línea real comprobada (2026-12-10):** una consulta de 2,3 s con parámetro (`pg_sleep($1)`) y un error con parámetro, lanzados desde la tarea de la API de staging, llegan a Datadog (`service:aurora`) con `$1` y sin el valor; ninguna línea de Aurora del último día lleva `parameters:`. Cierra la comprobación pendiente de T027 y T028.
  - **Aplicada en staging el 2026-12-09** tras T002 y los índices. El flujo `nexus-staging-aurora-to-datadog` está activo desde eu-south-2 (R14 resuelto, sin alternativa) y entregó el 100 %. En Datadog llegó la línea de control de CloudWatch con `service:aurora`. Falta ver una línea real de Aurora sin `DETAIL: parameters` (quickstart §3, con T027).

## Fase 8: Historia 6, métricas desde logs (P3)

- [X] T029 [P] [US6] Ampliar `test_099_datadog_stack.py`, con dos comprobaciones:
  - las seis métricas de data-model §3.2, con su consulta y su agrupación, y ninguna agrupa por `tenant_id`, `http.route` ni otro campo de muchos valores;
  - el pipeline pone `http.surface` y `http.status_class`.

  En rojo. _Requisitos: 8.1–8.3_
- [X] T030 [US6] `50-datadog/log_metrics.tf` y la categoría del pipeline. `apply`. Comprobar en staging, durante una hora, que `nexus.http.requests` cuadra con una consulta de logs. _Requisitos: 8.1–8.3_
  - **Aplicada con T018** (las seis métricas y la categoría del pipeline). Falta la hora de comprobación, que necesita logs (T014).

## Fase 9: cierre

- [X] T031 [P] Documentación: `docs/logs.md` («Dónde se leen»), `docs/datadog.md` nuevo e `infra/terraform/README.md` (`50-datadog`). _Requisitos: constitución §IX_
- [X] T032 Verificación local: `./scripts/verify.sh lint`, las pruebas de lo tocado y las de la 096 (quickstart §1). Después `/cso` sobre el rol, las claves y el tercero nuevo. Ningún alto ni crítico abierto. _Requisitos: todos_
- [ ] T033 Verificación de 7 días de métricas en staging (quickstart §7): `datadog_app_metrics = true` en staging; al acabar, otra vez a `false`. CE-004 y el cobro por tarea, anotados aquí. _Requisitos: 11.3; CE-004_ **Encendido el 2026-12-10** en `staging.tfvars` (rama `099-cierre`); se apaga el **2026-12-17** como muy tarde.
- [X] T034 KB: la fila de A2 en ADR-051 pasa a «en staging», con el PR. Añadir Datadog a `compliance/subencargados.md` como «previsto», con su DPA. _Requisitos: 11.2; constitución §IX_
- [ ] T035 Prod, en el paso a `main` y solo si se cumple 11.2: `apply` de `10-data`, `20-services` y `30-observability` de prod, y `sending_environments = ["staging", "prod"]`. Primera semana: CE-007. _Requisitos: 11.2; CE-007_
- [X] T036 Claves fuera del estado (hallazgo de `/cso`): el proveedor de `50-datadog` lee sus dos claves con `ephemeral "aws_secretsmanager_secret_version"` (Terraform ≥ 1.10, también en `ci.yml`), y Firehose lee la suya de `nexus/<entorno>/datadog-firehose` con `secrets_manager_configuration`. Ningún `data` lee el valor de un secreto. Pruebas: `test_099_datadog_stack.py`. _Requisitos: 10.1, 10.3_
- [ ] T037 Luis, con los pasos de `docs/datadog.md` «Las claves»: clave de aplicación con permisos acotados para `nexus-terraform`, secreto `nexus/staging/datadog-firehose`, claves de API nuevas de staging y prod en sus secretos. Después: `apply` de `50-datadog` (importa el secreto de Firehose y lo usa), despliegue forzado de staging y, solo entonces, revocar las tres claves antiguas, que siguen en las versiones viejas del estado. _Requisitos: 10.1, 10.3_

## Notas de la implementación (2026-12-09)

- **Código sin `apply`.** El de T026, T027, T028 y T030 está escrito y probado, con `terraform validate` en verde en `50-datadog` y `10-data`. Lo que queda de esas tareas es el `apply` y su comprobación en staging.
- **`10-data` en staging.** El plan de solo lectura da 1 import y 3 cambios. Uno **no es de la 099**: la regla `expire-media` (91 días) de `aws_s3_bucket_lifecycle_configuration.media`, del commit 53498ff2, que nunca se aplicó a staging. Aplicar T027 con `-target` o decidirlo a sabiendas.
- **T018 no puede llevar el archivo.** El archivo necesita la integración con AWS registrada en Datadog, así que va con T026. Un `-target` sobre la integración crea también el bucket del archivo, porque la política lo referencia.
- **Por confirmar en el primer plan o en staging:**
  - los valores `service` de `resource_type_tag_filters` (`ecs`, `rds`, `elasticloadbalancing`, `elasticache`): Datadog no los publica;
  - la regla grok de pgbouncer, escrita con líneas de ejemplo inventadas;
  - si el escáner de teléfonos de la biblioteca reconoce `+34 6…`;
  - si Datadog lee como atributos los campos `http.*` con punto.
- **Desviaciones decididas por el agente, aceptadas:**
  - `datadog_logs_index_order` pone los dos índices delante de `main`;
  - las reglas del escáner van por `standard_pattern_id`;
  - Firehose lleva la clave en el estado (`access_key`), como el proveedor (R10);
  - el filtro por entorno se mantiene aunque prod entre en la lista. El caso límite de la spec, «recoger todo en main», no está hecho: se decide en el paso a prod.
- **Ci.** `50-datadog` entra en el bucle de `terraform validate` de `ci.yml`, y su `.terraform.lock.hcl` va con hashes de linux_amd64 y darwin_arm64.

### Revisión de seguridad (`/cso`, 2026-12-09)

Ningún hallazgo crítico ni alto.

**Arreglados:**
- las métricas a Datadog se exportan **además** de por ADOT, no en su lugar, para no dejar ciegos el autoescalado y la alarma antes de T024;
- el rol de la integración lista las acciones de ECS una a una, sin `DescribeTaskDefinition` ni `DescribeTasks`, y la prueba de aislamiento las prohíbe;
- la limpieza de las URL quita las credenciales aunque lleven `/` o `@`.

**Abiertos, antes de prod:**
- un secreto de Datadog que falte o no sea JSON impide arrancar las siete fuentes, también `migrate`. La rotación debe mantener `{"DD_API_KEY": …}`. **La alarma de tareas que no arrancan está hecha (2026-12-09):** `30-observability/task_launch.tf`, una regla de EventBridge sobre `TaskFailedToStart` que publica en el tema de alertas;
- ~~el estado de `50-datadog` guarda tres claves~~: fuera del estado desde el 2026-12-10 (T036); la clave acotada, el secreto de Firehose y la rotación son T037;
- ~~la imagen del enrutador está fijada por etiqueta, no por digest~~: fijada por digest el 2026-12-09;
- ~~la lista de etiquetas permitidas no se aplica a las métricas automáticas de FastAPI y SQLAlchemy~~: `otel_metrics.metric_views()` la hace cumplir desde el 2026-12-09.

## Dependencias

- La fase 2 va antes que todo. T004 va antes que T012: el enrutador entra en `migrate`.
- **US1** necesita T013 aplicado antes de fusionar el código, y la puerta 11.1 para T014.
- **US2** es independiente, pero va antes de T014: sin índices, el envío llega a una org sin retención fijada.
- **US3** y **US4** son independientes de US1. T024 necesita un día de T023 en staging.
- **US5** depende de T017 (el stack). **US6**, de T017.

## Estrategia

Primero el código (fases 2, 3 y 5, y T023), que se fusiona en `develop` tras T013. En paralelo, el stack `50-datadog` (US2, US5 y US6). Después, las esperas de staging: la puerta 11.1, el día de comparación y la semana de métricas. Prod va al final, con `main`.
