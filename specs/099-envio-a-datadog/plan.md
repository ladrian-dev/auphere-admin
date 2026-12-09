# Plan de implementación: envío a Datadog

**Rama**: `099-envio-a-datadog` · **Fecha**: 2026-12-09 · **Spec**: [spec.md](spec.md)

## Resumen

Los logs de siete contenedores van a Datadog EU1 por un enrutador de logs (FireLens con `aws-for-fluent-bit`), y siguen llegando a CloudWatch con la misma línea de hoy (envío doble). Un stack nuevo, `50-datadog`, con un solo workspace, monta:

- **lo de la org de Datadog:** pipeline, índices con cuota, escáner, métricas desde logs y archivo en S3;
- **lo de la cuenta de AWS:** el rol de la integración, filtrado por entorno, el archivo y Firehose para Aurora.

En la app cambian cuatro cosas:

- las líneas sueltas pasan por la cadena de la 096;
- un paso nuevo quita las URL firmadas;
- las métricas pierden las etiquetas caras;
- dos métricas del autoescalado se publican directamente en CloudWatch (`Nexus/Scaling`), lo que permite retirar ADOT, EMF y X-Ray.

Todo lo que la documentación no confirma se comprueba en staging antes de construir encima: la región, Firehose, el filtro por entorno y el cobro de OTLP. Cada comprobación lleva su alternativa escrita en [research.md](research.md).

## Contexto técnico

**Lenguaje/versión**: Python 3.11 (api y worker); HCL de Terraform (≥ 1.9); configuración de Fluent Bit; YAML de GitHub Actions.

**Dependencias principales**:

| Dependencia | Licencia | Notas |
|---|---|---|
| `aws-for-fluent-bit:init-3.5.11` | Apache-2.0 | Imagen de AWS, réplica regional en ECR |
| Proveedor de Terraform `DataDog/datadog` `~> 4.32` | MPL-2.0 | Herramienta, no se distribuye |
| `boto3` | — | Ya estaba en las dos imágenes |
| `opentelemetry-exporter-otlp-proto-http` | — | Ya estaba en las dos imágenes |

**Almacenamiento**: dos buckets de S3 nuevos, el archivo de logs y la configuración del enrutador (`data-model.md` §2). Ninguna tabla.

**Pruebas**: pytest.
- **Aislamiento** (`apps/api/tests/isolation/`): etiquetas de métricas, rol de la integración y URL firmadas.
- **Unitarias de la API**: lectura estática del Terraform, como `test_096_infra_logs.py`, la cadena de logs, la publicación del autoescalado y `release.sh`.
- **Unitarias del worker**: lo que toca `litellm_map` y la cola.

**Plataforma**: ECS Fargate (versión de plataforma 1.4.0 o superior), en eu-south-2; Datadog EU1.

**Objetivos de rendimiento**: el paso `strip_url_secrets` cabe en la prueba de velocidad de la 096 (menos de 4 veces la cadena anterior).

**Restricciones**:
- la línea que llega a CloudWatch es idéntica a la de hoy (los cuatro filtros de métricas siguen casando);
- nada sale de prod antes de `main`;
- ninguna clave pasa por una persona;
- ninguna prueba de aislamiento existente cambia sus aserciones.

**Escala/alcance**:
- unas 17.000 líneas al día en prod y menos en staging;
- 7 fuentes de logs en 7 familias de tareas;
- 11 instrumentos de métricas más los de Companion;
- 6 métricas desde logs.

## Constitution Check

*Antes de la Fase 0 y otra vez después del diseño: las dos en verde.*

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento entre tenants | ☑ | Toca la garantía 6: `tenant_id` va a Datadog como atributo de log y nunca como etiqueta de métrica. Pruebas en `tests/isolation/`: `test_099_metrics_carry_no_tenant.py` (12.2), `test_099_datadog_role_reads_nothing_else.py` (12.3) y `test_099_logs_carry_no_signed_url.py` (2.2). Las de la 096 siguen sin cambiar |
| II | Corte por superficie de confianza | ☑ | Superficie `0`, sin superficie de agente nueva. El tercero nuevo (Datadog) es de operación, no del agente, y su RGPD se cubre con la puerta 11.2 |
| III | Lo leído es dato | ☑ | No cambia qué ve el agente |
| IV | Acción `mutates` con aprobación | ☑ | No añade acciones |
| V | Estados honestos | ☑ | Sin interfaz. Un envío caído deja rastro en `/nexus/<entorno>/log-router`, y la publicación fallida avisa (`scaling_metrics.publish_failed`) |
| VI | Por API | ☑ | No aplica |
| VII | Test primero | ☑ | Cada historia de `tasks.md` empieza por sus pruebas en rojo. Lo que una prueba no puede ver (la región, Firehose, el cobro) se comprueba en staging con su criterio escrito en `quickstart.md` |
| VIII | Licencias leídas | ☑ | `aws-for-fluent-bit` es Apache-2.0: «This project is licensed under the Apache-2.0 License.» El proveedor de Datadog es MPL-2.0 y es herramienta. Ninguna AGPL |
| IX | La KB es dueña del porqué | ☑ | [[ADR-051-observabilidad-en-datadog]]. Su fila de A2 apunta a esta spec, con los siete cambios |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 6 y la privacidad del cliente final en un tercero | `test_099_metrics_carry_no_tenant.py`, `test_099_datadog_role_reads_nothing_else.py` y `test_099_logs_carry_no_signed_url.py` |
| **Licencias** | `aws-for-fluent-bit` (Apache-2.0) y el proveedor `DataDog/datadog` (MPL-2.0, herramienta) | La tarea de licencias, que cita los párrafos en `research.md` R17 y R21 |
| **Medidor** | Ningún gasto del partner. El gasto propio en Datadog se mide frente al techo de 120 US$ (CE-007); el monitor de gasto es de A3 | La tarea de medir CE-007 |

## Diseño

### 1. Líneas limpias (R2 y R3; criterios 2.1–2.3)

- **`log_pipeline.configure()`** llama a `logging.captureWarnings(True)`.
- **Paso nuevo, `strip_url_secrets`**, entre `error_fields` y `pseudonymize`. Recorre los valores de texto, también los anidados de `error`. Donde hay `://`, quita las credenciales y deja la consulta y el fragmento en `?…`.
- **`nexus_api/core/litellm_map.py`**: `litellm.suppress_debug_info = True` al preparar el módulo.
- **`apps/api/alembic/env.py`**: en vez de `fileConfig`, llama a `log_pipeline.configure(dev=False)`, con la clave de `Settings`, igual que la app.
- **`apps/api/scripts/release.sh`**: la función `log_event` sustituye cada `echo`.

### 2. Métricas (R4, R6 y R16; criterios 5.1–5.5)

- **`record_turn(duration_ms, intent, channel)`**: la firma pierde `tenant_id`, y el instrumento solo lleva `channel` (`data-model.md` §3.1).
- **`record_turn_error(stage)`**.
- **`record_llm_call`**: etiqueta `provider`, sacada de `provider_of(model)`. Los tokens se quedan con `type` y `model`.
- **`ALLOWED_LABELS`** en `otel_metrics.py`, y una comprobación en `_instrument` que, en pruebas, lanza si una etiqueta no está permitida.
- **`install_metrics`**: con `settings.datadog_metrics` (`NEXUS_DATADOG_METRICS`), usa `OTLPMetricExporter(endpoint="https://otlp.datadoghq.eu/v1/metrics", headers={"dd-api-key": …}, preferred_temporality=<delta para Counter, Histogram y ObservableCounter>)`. Si no, mantiene el comportamiento de hoy.
- **`Settings.datadog_api_key`** es un `SecretStr`.
- **Un filtro de `logging`** deja como mucho un aviso del exportador cada 5 minutos.

### 3. Autoescalado (R5; criterios 6.1–6.5)

- **`nexus_api/core/scaling_metrics.py`** con:
  - `start_scaling_publisher(kind)`, donde `kind` es `queue` o `outbound`. La arrancan el consumidor del `runner` y el despachador de `egress`.
  - Un bucle que publica cada 60 s con `put_metric_data` en `Nexus/Scaling`, dentro de `asyncio.to_thread`. Nada hasta la primera medición; un aviso cada 5 minutos como mucho.
- **Terraform**:
  - política `cloudwatch:PutMetricData`, con la condición `cloudwatch:namespace`, para `runner` y `egress`;
  - después de la comparación, `autoscaling.tf` y `30-observability/alarms.tf` pasan a `Nexus/Scaling`;
  - al final se retiran `adot_sidecar`, `adot_config`, el grupo `emf`, `task_adot` y `xray.tf`, y la app pasa al endpoint de Datadog (variable `datadog_app_metrics`).

### 4. Enrutador de logs (R1, R8 y R17; criterios 1.1–1.5 y 9.1–9.3)

En `20-services`:

- **`log_router.tf`**:
  - el bucket `nexus-<entorno>-log-router-config`, con `aws_s3_object` de `log-router/extra.conf`;
  - el grupo `/nexus/<entorno>/log-router` (7 días);
  - `local.log_router(svc)`, que devuelve el contenedor del enrutador:
    - imagen por `var.log_router_image`, no esencial, con `restartPolicy`;
    - `firelensConfiguration` de tipo `fluentbit`;
    - `secretOptions` de la clave;
    - variables `NEXUS_LOG_SERVICE`, `NEXUS_LOG_GROUP`, `NEXUS_ENV` y `aws_fluent_bit_init_s3_1`;
    - y su propio `awslogs` al grupo `log-router`;
  - `local.log_sources`, la lista de `data-model.md` §1.
- **`taskdefs.tf`, `pgbouncer.tf` y `migrate.tf`**: los contenedores de la lista pasan a `logDriver = "awsfirelens"`, con `log-driver-buffer-limit`, más el enrutador. Esto va detrás de `var.log_router_enabled`, que es `false` hasta pasar la puerta 11.1.
- **`cluster_iam.tf`**:
  - un rol de tarea para `pgbouncer`;
  - en los roles de tarea de las siete fuentes, la política `log-router`: escribir en `/nexus/<entorno>/*` y leer la configuración del bucket;
  - en `execution` y `execution_proxy`, permiso para leer `nexus/<entorno>/datadog`.

### 5. Stack `50-datadog` (R9, R10, R13–R15, R18 y R19; criterios 3.x, 4.x, 7.1–7.4, 8.x y 10.x)

Un solo workspace, `shared`. Proveedores `aws` y `datadog` (`api_url = "https://api.datadoghq.eu/"`). Ficheros:

| Fichero | Qué lleva |
|---|---|
| `versions.tf` | Proveedores, backend (`nexus/50-datadog.tfstate`), comprobación del workspace |
| `secrets.tf` | `import` de los tres secretos, data sources de sus valores para el proveedor |
| `integration_aws.tf` | El identificador externo, el rol y su política (R13), y la cuenta con la región, los espacios y `resource_type_tag_filters` por entorno de `var.sending_environments` |
| `archive.tf` | El bucket, su ciclo de vida y `datadog_logs_archive` por entorno |
| `indexes.tf` | `nexus-prod` y `nexus-staging`, con retención y cuota |
| `pipeline.tf` | Pipeline `nexus` con:<br>- remapeo de estado, servicio y versión;<br>- `error.*` y `http.*` como atributos estándar;<br>- categoría `http.surface` y `http.status_class`;<br>- parser de pgbouncer |
| `sds.tf` | Grupo y reglas (`data-model.md` §4) |
| `log_metrics.tf` | Las seis de `data-model.md` §3.2 |
| `firehose_aurora.tf` | Por entorno de `sending_environments`: Firehose con destino HTTP de Datadog, bucket de respaldo y suscripción del grupo de Aurora |

### 6. Aurora (R11 y R20; criterios 7.5–7.7)

En `10-data/aurora.tf`:
- los tres parámetros del grupo de clúster;
- `aws_cloudwatch_log_group.aurora_postgresql` importado, con `retention_in_days = 1`.

### 7. Despliegues (R7)

`deploy-staging.yml` y `deploy-prod.yml` leen el código de salida del contenedor `migrate` por su nombre.

### 8. Documentación

- **`docs/logs.md`**: una sección «Dónde se leen», con Datadog, el envío doble, los índices y el escáner.
- **`infra/terraform/README.md`**: `50-datadog` y su workspace único.
- **`docs/datadog.md`**, nuevo: cómo se aplica, qué comprobar y cómo se apaga el envío.

### Orden de despliegue

1. **Código** (§1, §2 sin exportar a Datadog, §3 publicando en `Nexus/Scaling` y §7), con el `apply` de los permisos de `20-services` en staging antes de fusionar. Despliega solo.
2. **`50-datadog`** con `sending_environments = ["staging"]`. Primero la integración sola (comprobación R13), y después el resto.
3. **`10-data` en staging** (Aurora), y Firehose de staging (comprobación R14).
4. **Tras la puerta 11.1**: `20-services` en staging con `log_router_enabled = true` (envío doble). Se mide CE-001.
5. **Un día de comparación de la métrica del autoescalado.** Después, `20-services` y `30-observability` (con `-target`) pasan a `Nexus/Scaling`, se retira ADOT y X-Ray, y se encienden las métricas de staging durante la verificación (≤ 7 días). Se mide CE-005 y se apagan.
6. **Prod, en el paso a `main`**, si se cumple el criterio 11.2: `10-data`, `20-services` y `30-observability` de prod, y `sending_environments = ["staging", "prod"]`.

## Estructura

### Documentación (esta feature)

```
specs/099-envio-a-datadog/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md, tasks.md
└── checklists/requirements.md
```

### Código

```
apps/api/src/nexus_api/core/log_pipeline.py      strip_url_secrets, captureWarnings
apps/api/src/nexus_api/core/otel_metrics.py      etiquetas, exportador de Datadog
apps/api/src/nexus_api/core/scaling_metrics.py   nuevo
apps/api/src/nexus_api/core/litellm_map.py       suppress_debug_info
apps/api/src/nexus_api/config.py                 datadog_api_key, datadog_metrics
apps/api/alembic/env.py, apps/api/scripts/release.sh
apps/worker/src/nexus_worker/streams/{consumer,outbound}.py, runtime/llm.py
infra/terraform/10-data/aurora.tf
infra/terraform/20-services/{log_router.tf, log-router/extra.conf, taskdefs.tf, pgbouncer.tf, migrate.tf, cluster_iam.tf, autoscaling.tf, variables.tf, *.tfvars}
infra/terraform/30-observability/{alarms.tf, xray.tf}
infra/terraform/50-datadog/*                       nuevo
.github/workflows/deploy-{staging,prod}.yml
apps/api/tests/isolation/test_099_*.py, apps/api/tests/unit/test_099_*.py
docs/logs.md, docs/datadog.md, infra/terraform/README.md
```

## Complejidad que la spec no pedía

- **`turn_latency_ms` sin `intent` y `llm_call_ms` por `provider`.** Sin ese recorte no se cabe en 300 series (`data-model.md` §3).
- **Un grupo de CloudWatch para el enrutador.** Es la única forma de ver que falla el envío.
- **Un rol de tarea para `pgbouncer`.** El enrutador necesita credenciales para escribir en CloudWatch.
- **El cambio en los dos despliegues.** Sin él, una migración fallida podría pasar como buena.

## Estimación

Unos 8–10 días de trabajo, más las esperas de staging: la puerta 11.1, un día de comparación y hasta 7 de verificación. La propuesta decía 4–5.
